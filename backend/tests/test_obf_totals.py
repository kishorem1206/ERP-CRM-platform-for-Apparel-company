"""Order Booking Form, phase 3: other entries, complement items and totals.

Order-level discounts and charges (% or fixed, or a retail coupon) are
spread over the paid lines in proportion to their value, before tax, and the
lines add up to each entry exactly. Free (complement) lines carry no price,
discount or tax. The net total is rounded to the rupee. An advance received
with the order is a receipt linked to it, and settles the order's invoice.

Run: python -m pytest tests/test_obf_totals.py -q
"""
import random
import uuid
from datetime import date
from decimal import Decimal

import pytest
from sqlalchemy import text

from app.domain.business_rules import BusinessRulesError
from app.services.sales import order_amounts
from app.services.retail import RetailService
from tests.test_tenant_rls import API, _run, _session

D = Decimal


def _line(price, qty, gst=5, disc=0, free=False):
    return {"unit_price": D(str(price)), "quantity": D(str(qty)), "discount_pct": D(str(disc)),
            "gst_rate": D(str(gst)), "is_free": free}


def test_spread_adds_up_and_free_lines_carry_nothing():
    lines = [_line(100, 10), _line("333.33", 3, gst=12), _line(0, 5, free=True)]
    charges = [{"name": "Trade", "kind": "discount", "pct": D("10")},
               {"name": "Freight", "kind": "charge", "amount": D("50")}]
    out, applied, t = order_amounts(lines, charges, intrastate=True)
    assert applied == [D("200.00"), D("50.00")]
    assert [o["order_discount_amount"] for o in out] == [D("75.00"), D("75.00"), D("0")]
    assert [o["taxable_amount"] for o in out] == [D("925.00"), D("924.99"), D("0")]
    assert out[2]["total_amount"] == 0 and out[2]["cgst_amount"] == 0
    assert t["subtotal"] == D("1999.99") and t["discount_amount"] == D("200.00") and t["charges_amount"] == D("50.00")
    assert t["taxable_amount"] == t["subtotal"] - t["discount_amount"] + t["charges_amount"]
    exact = sum(o["total_amount"] for o in out)
    assert exact == D("2007.23") and t["total_amount"] == D("2007") and t["round_off"] == D("-0.23")

    # Half a rupee rounds up.
    _, _, t = order_amounts([_line("100.50", 1, gst=0)], [], intrastate=True)
    assert t["total_amount"] == D("101") and t["round_off"] == D("0.50")
    # Interstate: all tax is IGST.
    out, _, t = order_amounts([_line(100, 1, gst=5)], [], intrastate=False)
    assert out[0]["igst_amount"] == D("5.00") and t["cgst_amount"] == 0


def test_spread_is_exact_for_many_lines():
    rnd = random.Random(7)
    for _ in range(200):
        lines = [_line(D(rnd.randint(1, 99999)) / 100, rnd.randint(1, 40), gst=rnd.choice([0, 5, 12, 18]),
                       disc=rnd.choice([0, 0, 5, 12.5])) for _ in range(rnd.randint(1, 12))]
        pct = D(rnd.randint(1, 3000)) / 100
        charges = [{"name": "A", "kind": "discount", "pct": pct},
                   {"name": "B", "kind": "charge", "amount": D(rnd.randint(1, 50000)) / 100}]
        out, applied, t = order_amounts(lines, charges, intrastate=rnd.random() < 0.5)
        assert sum(o["order_discount_amount"] for o in out) == applied[0] - applied[1]
        assert all(o["taxable_amount"] >= 0 for o in out)
        assert t["taxable_amount"] == t["subtotal"] - t["discount_amount"] + t["charges_amount"]
        assert abs(t["round_off"]) <= D("0.50")
        assert t["total_amount"] == sum(o["total_amount"] for o in out) + t["round_off"]


def test_entry_rules():
    lines = [_line(100, 2), _line(50, 2)]
    # A fixed discount above the items' value is refused, a coupon's is cut to it.
    with pytest.raises(BusinessRulesError) as e:
        order_amounts(lines, [{"name": "Big", "kind": "discount", "amount": D("301")}], True)
    assert e.value.code == "DISCOUNT_TOO_BIG"
    _, applied, _ = order_amounts(lines, [{"name": "C", "kind": "discount", "amount": D("301"), "clamp": True}], True)
    assert applied == [D("300.00")]
    # Two discounts that together pass the value are refused.
    with pytest.raises(BusinessRulesError):
        order_amounts(lines, [{"name": "A", "kind": "discount", "pct": D("60")},
                              {"name": "B", "kind": "discount", "pct": D("60")}], True)
    # A cap; an entry on some lines only.
    out, applied, _ = order_amounts(lines, [{"name": "C", "kind": "discount", "pct": D("50"), "cap": D("40"), "idxs": [1]}], True)
    assert applied == [D("40.00")] and out[0]["order_discount_amount"] == 0 and out[1]["order_discount_amount"] == D("40.00")
    # Nothing priced to apply to.
    with pytest.raises(BusinessRulesError) as e:
        order_amounts([_line(0, 3, free=True)], [{"name": "A", "kind": "discount", "pct": D("5")}], True)
    assert e.value.code == "NOTHING_TO_APPLY"


async def _coupon(conn, company, code, **kw):
    vals = {"kind": "manual", "discount_type": "percent", "discount_value": 10, "min_purchase": 0, "max_discount": None,
            "start": "2026-01-01", "expiry": "2030-12-31", "max_uses": None, "per_customer_limit": None,
            "product_ids": "{}", "status": "active", **kw}
    await conn.execute(text(
        "INSERT INTO retail_coupons (id, company_id, code, name, kind, discount_type, discount_value, min_purchase, "
        "max_discount, start_date, expiry_date, max_uses, per_customer_limit, product_ids, status, created_at) "
        "VALUES (gen_random_uuid(), :co, :code, :code, :kind, :discount_type, :discount_value, :min_purchase, "
        ":max_discount, :start, :expiry, :max_uses, :per_customer_limit, "
        "CAST(CAST(:product_ids AS text) AS uuid[]), :status, now())"),
        {"co": company, "code": code, **vals, "start": date.fromisoformat(vals["start"]),
         "expiry": date.fromisoformat(vals["expiry"])})


def test_order_form_totals_coupons_and_advance():
    async def check(c, conn, w):
        tag = uuid.uuid4().hex[:6].upper()
        await conn.execute(text("UPDATE companies SET state_code = 33 WHERE id = :c"), {"c": w.b.company})
        r = await c.post(f"{API}/sales/customers", json={"code": f"T{tag}", "legal_name": f"QA Totals {tag}"}, headers=w.B)
        cust = r.json()["data"]["id"]
        await conn.execute(text(
            "INSERT INTO customer_addresses (id, customer_id, address_type, line1, city, state, state_code, country, is_default) "
            "VALUES (gen_random_uuid(), :c, 'billing', '1 Mill Road', 'Town', 'Tamil Nadu', 33, 'India', true)"), {"c": cust})
        prod, v1 = (await conn.execute(text(
            "SELECT p.id, v.id FROM products p JOIN product_variants v ON v.product_id = p.id "
            "WHERE p.company_id = :c LIMIT 1"), {"c": w.b.company})).first()
        unit = (await conn.execute(text(
            "SELECT id FROM units WHERE company_id = :c OR company_id IS NULL LIMIT 1"), {"c": w.b.company})).scalar()

        def ln(price, qty, gst=5, **kw):
            return {"product_id": str(prod), "variant_id": str(v1), "unit_id": str(unit),
                    "quantity": qty, "unit_price": price, "gst_rate": gst, **kw}
        lines = [ln(100, 10), ln("333.33", 3, gst=12), ln(0, 5, is_free=True)]
        url = f"{API}/sales/orders"
        n = 0

        def body(**kw):
            nonlocal n
            n += 1
            return {"customer_id": cust, "order_date": "2026-12-18", "customer_po_number": f"T-{tag}-{n}",
                    "items": lines, **kw}

        trade = {"name": "Trade discount", "pct": 10}
        freight = {"name": "Freight", "kind": "charge", "amount": 50}

        # Bad entries and free lines with a rate are refused before anything is saved.
        for bad in ({"name": "X", "pct": 5, "amount": 5}, {"name": "X"}, {"pct": 5},
                    {"name": "X", "pct": 101}, {"coupon_code": "ANY", "kind": "charge"},
                    {"coupon_code": "ANY", "pct": 5}):
            r = await c.post(url, json=body(charges=[bad]), headers=w.B)
            assert r.status_code == 422, (bad, r.text[:200])
        r = await c.post(url, json=body(items=[ln(10, 1, is_free=True)]), headers=w.B)
        assert r.status_code == 422 and "free" in r.text
        r = await c.post(url, json=body(charges=[{"name": "Too much", "amount": 5000}]), headers=w.B)
        assert r.status_code == 422 and r.json()["error"]["code"] == "DISCOUNT_TOO_BIG"
        r = await c.post(url, json=body(charges=[trade], received_amount=999999), headers=w.B)
        assert r.status_code == 422 and r.json()["error"]["code"] == "RECEIVED_TOO_MUCH"
        left = (await conn.execute(text(
            "SELECT count(*) FROM sales_orders WHERE customer_id = :c"), {"c": cust})).scalar()
        assert left == 0

        # The form's totals come from the server, worked out as saving would; nothing is saved.
        tot_url = f"{url}/totals"
        r = await c.post(tot_url, json={"items": lines, "charges": [trade, freight], "intrastate": True}, headers=w.B)
        assert r.status_code == 200, r.text
        t = r.json()["data"]
        assert D(t["total_amount"]) == D("2007") and D(t["round_off"]) == D("-0.23") and D(t["taxable_amount"]) == D("1849.99")
        assert [D(x) for x in t["charges"]] == [D("200.00"), D("50.00")] and t["charge_names"] == ["Trade discount", "Freight"]
        assert [D(l["order_discount_amount"]) for l in t["lines"]] == [D("75"), D("75"), D("0")]
        assert D(t["lines"][1]["tax_amount"]) == D("111.00") and D(t["lines"][2]["total_amount"]) == 0
        r = await c.post(tot_url, json={"items": lines, "charges": [{"name": "Too much", "amount": 5000}]}, headers=w.B)
        assert r.status_code == 422 and r.json()["error"]["code"] == "DISCOUNT_TOO_BIG"
        assert (await c.post(tot_url, json={"items": lines}, headers=w.A)).status_code == 404
        assert (await conn.execute(text("SELECT count(*) FROM sales_orders WHERE customer_id = :c"), {"c": cust})).scalar() == 0

        # The worked order: 10% trade discount, ₹50 freight, a free carry bag, ₹500 advance.
        r = await c.post(url, json=body(charges=[trade, freight], received_amount=500, receipt_mode="upi",
                                        receipt_reference="UTR123"), headers=w.B)
        assert r.status_code == 201, r.text
        o = r.json()["data"]
        assert [(x["name"], x["kind"], D(x["applied_amount"])) for x in o["charges"]] == [
            ("Trade discount", "discount", D("200.00")), ("Freight", "charge", D("50.00"))]
        free = o["items"][2]
        assert free["is_free"] and D(free["taxable_amount"]) == 0 and D(free["gst_rate"]) == 0 and D(free["total_amount"]) == 0
        assert [D(i["order_discount_amount"]) for i in o["items"]] == [D("75"), D("75"), D("0")]
        assert D(o["subtotal"]) == D("1999.99") and D(o["discount_amount"]) == D("200")
        assert D(o["taxable_amount"]) == D("1849.99") and D(o["total_amount"]) == D("2007")
        assert D(o["round_off"]) == D("-0.23") and D(o["total_qty"]) == 18
        assert D(o["received_amount"]) == 500
        pay = (await conn.execute(text(
            "SELECT amount, payment_mode, reference, customer_id FROM payments WHERE sales_order_id = :o"),
            {"o": o["id"]})).all()
        assert [(p[0], p[1], p[2], str(p[3])) for p in pay] == [(D("500.00"), "upi", "UTR123", cust)]

        # Invoicing the whole order: the net total, its round-off, and the advance applied.
        r = await c.post(f"{API}/sales/invoices", json={"sales_order_id": o["id"], "invoice_date": "2026-12-20"}, headers=w.B)
        assert r.status_code == 201, r.text
        inv = r.json()["data"]
        assert D(inv["total_amount"]) == D("2007") and D(inv["round_off"]) == D("-0.23")
        assert D(inv["discount_amount"]) == D("200") and D(inv["taxable_amount"]) == D("1849.99")
        assert D(inv["paid_amount"]) == 500 and D(inv["balance_amount"]) == D("1507") and inv["status"] == "partial"

        # Both print, with their entries and round-off.
        for doc in (f"sales-orders/{o['id']}", f"invoices/{inv['id']}"):
            r = await c.get(f"{API}/documents/{doc}/pdf", headers=w.B)
            assert r.status_code == 200 and r.content[:4] == b"%PDF", (doc, r.text[:200])

        # Coupons follow the retail rules; uses on order forms count.
        await _coupon(conn, w.b.company, f"EXP{tag}", start="2025-01-01", expiry="2025-12-31")
        await _coupon(conn, w.b.company, f"ONE{tag}", per_customer_limit=1)
        await _coupon(conn, w.b.company, f"MIN{tag}", min_purchase=5000)
        await _coupon(conn, w.b.company, f"OFF{tag}", status="inactive")
        await _coupon(conn, w.b.company, f"PRD{tag}", product_ids="{" + str(uuid.uuid4()) + "}")
        await _coupon(conn, w.b.company, f"OK{tag}", max_discount=150, max_uses=1)
        for code, err in ((f"EXP{tag}", "COUPON_EXPIRED"), (f"ONE{tag}", "COUPON_RETAIL_ONLY"),
                          (f"MIN{tag}", "COUPON_MIN_PURCHASE"), (f"OFF{tag}", "COUPON_INACTIVE"),
                          (f"PRD{tag}", "COUPON_NOT_APPLICABLE"), ("NOSUCH", "COUPON_INVALID")):
            r = await c.post(url, json=body(charges=[{"coupon_code": code}]), headers=w.B)
            assert r.status_code == 422 and r.json()["error"]["code"] == err, (code, r.text)
            r = await c.post(f"{url}/totals", json={"items": lines, "charges": [{"coupon_code": code}]}, headers=w.B)
            assert r.status_code == 422 and r.json()["error"]["code"] == err, (code, r.text)
        r = await c.post(url, json=body(charges=[{"coupon_code": f"ok{tag}"}, {"coupon_code": f"OK{tag}"}]), headers=w.B)
        assert r.status_code == 422 and "once" in r.text
        r = await c.post(url, json=body(charges=[{"coupon_code": f" ok{tag} "}]), headers=w.B)
        assert r.status_code == 201, r.text
        oc = r.json()["data"]
        ch = oc["charges"][0]
        assert ch["name"] == f"Coupon OK{tag}" and D(ch["applied_amount"]) == 150 and ch["coupon_id"]
        r = await c.post(url, json=body(charges=[{"coupon_code": f"OK{tag}"}]), headers=w.B)
        assert r.status_code == 422 and r.json()["error"]["code"] == "COUPON_USED_UP"
        # Cancelling the order frees the use.
        assert (await c.post(f"{url}/{oc['id']}/cancel", headers=w.B)).status_code == 200
        r = await c.post(url, json=body(charges=[{"coupon_code": f"OK{tag}"}]), headers=w.B)
        assert r.status_code == 201, r.text

        # Another company sees none of it, and can't use this company's coupon.
        assert (await c.get(f"{url}/{o['id']}", headers=w.A)).status_code == 404
        db = _session(conn)
        with pytest.raises(BusinessRulesError) as e:
            await RetailService(db).find_usable_coupon(f"OK{tag}", w.a_company, None, date(2026, 12, 18))
        assert e.value.code == "COUPON_INVALID"
    _run(check, http=True)
