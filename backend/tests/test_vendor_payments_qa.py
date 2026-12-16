"""Vendor payment QA fixes D-188..D-194: money is applied only to what is owed to
this vendor, and what's owed is always GRN total minus paid.

Run: python -m pytest tests/test_vendor_payments_qa.py -q
"""
import uuid
from decimal import Decimal

from sqlalchemy import text

from app.core.security import create_access_token
from app.utils.dates import business_today
from tests.test_tenant_rls import API, _run

TODAY = business_today().isoformat()
PERMS = ["purchase.view", "purchase.create", "purchase.grn_edit", "inventory.view", "inventory.receive",
         "finance.view", "finance.create", "reports.view"]


def _token(user, company, perms=PERMS):
    tok = create_access_token({"sub": str(user), "company_id": str(company), "email": "t", "permissions": perms})
    return {"Authorization": f"Bearer {tok}"}


def test_vendor_payment_applies_only_what_is_owed():
    async def check(c, conn, w):
        h = _token(w.b.user, w.b.company)
        tag = uuid.uuid4().hex[:6]
        product, variant, unit = (await conn.execute(text(
            "SELECT p.id, v.id, p.unit_id FROM products p JOIN product_variants v ON v.product_id = p.id "
            "WHERE p.company_id = :c AND p.unit_id IS NOT NULL LIMIT 1"), {"c": w.b.company})).one()

        async def vendor(code):
            r = await c.post(f"{API}/purchase/vendors", headers=h, json={
                "code": f"{code}{tag}", "name": f"QA VPAY {code} {tag}",
                "contacts": [{"name": "QA Contact", "phone": "9876543210", "is_primary": True}]})
            assert r.status_code == 201, r.text
            return r.json()["data"]["id"]

        async def grn(ven):  # 5 × ₹42
            r = await c.post(f"{API}/purchase/entries", headers=h, json={
                "vendor_id": ven, "warehouse_id": str(w.b.wh), "entry_date": TODAY,
                "invoice_number": f"B{uuid.uuid4().hex[:8]}", "invoice_date": TODAY,
                "items": [{"product_id": str(product), "variant_id": str(variant), "unit_id": str(unit),
                           "received_qty": 5, "accepted_qty": 5, "unit_price": 42}]})
            assert r.status_code == 201, r.text
            d = r.json()["data"]
            assert Decimal(d["balance_amount"]) == Decimal(d["total_amount"]) > 0  # D-194: a new GRN owes its total
            return d

        ven, other = await vendor("V"), await vendor("O")
        g1, g2, g_o = await grn(ven), await grn(ven), await grn(other)
        total = Decimal(g1["total_amount"])

        def pay(amount=100, allocs=None, **b):
            return c.post(f"{API}/finance/vendor-payments", headers=h, json={
                "vendor_id": ven, "payment_date": TODAY, "amount": amount, "payment_mode": "neft",
                "allocations": allocs if allocs is not None else [{"purchase_entry_id": g1["id"], "allocated_amount": amount}],
                **b})

        async def paid(g):
            return Decimal(str((await conn.execute(text("SELECT paid_amount FROM purchase_entries WHERE id = :i"),
                                                   {"i": g["id"]})).scalar()))

        # Refused, and no GRN moves.
        over = float(total) + 40
        for amount, allocs, extra in (
            (0, [], {}), (-5, [], {}),
            (100, [{"purchase_entry_id": g1["id"], "allocated_amount": 150}], {}),
            (over, [{"purchase_entry_id": g1["id"], "allocated_amount": over}], {}),
            (100, [{"purchase_entry_id": g1["id"], "allocated_amount": -10}], {}),
            (100, [{"purchase_entry_id": g_o["id"], "allocated_amount": 100}], {}),
            (300, [{"purchase_entry_id": g1["id"], "allocated_amount": 100}, {"purchase_entry_id": g1["id"], "allocated_amount": 100}], {}),
            (100, None, {"reference": "R" * 150}), (100, None, {"notes": "n" * 6000}), (1e15, [], {}),
            (100, None, {"payment_date": "2000-01-01"}),
        ):
            r = await pay(amount, allocs, **extra)
            assert r.status_code == 422, (amount, allocs, extra, r.status_code, r.text[:200])
        assert (await pay(50, [{"purchase_entry_id": str(uuid.uuid4()), "allocated_amount": 50}])).status_code == 404
        assert (await pay(50, [], vendor_id=str(uuid.uuid4()))).status_code == 404
        assert await paid(g1) == 0 and await paid(g_o) == 0

        # Part, then the rest across two GRNs; then nothing more; an advance is kept.
        r = await pay(100)
        assert r.status_code == 201, r.text
        assert r.json()["data"]["allocations"][0]["entry_number"] == g1["entry_number"]
        e = (await c.get(f"{API}/purchase/entries/{g1['id']}", headers=h)).json()["data"]
        assert e["payment_status"] == "partial" and Decimal(e["balance_amount"]) == total - 100
        rest = float(total - 100)
        r = await pay(rest + float(total) + 30, [{"purchase_entry_id": g1["id"], "allocated_amount": rest},
                                                 {"purchase_entry_id": g2["id"], "allocated_amount": float(total)}])
        assert r.status_code == 201, r.text
        d = r.json()["data"]
        assert Decimal(d["advance_amount"]) == 30 and Decimal(d["applied_amount"]) == Decimal(str(rest)) + total
        assert await paid(g1) == total and await paid(g2) == total
        r = await pay(10, [{"purchase_entry_id": g1["id"], "allocated_amount": 10}])
        assert r.status_code == 422 and "left to pay" in r.text

        # A paid GRN can't be edited below what's paid (D-194).
        item = g1["items"][0]
        r = await c.put(f"{API}/purchase/entries/{g1['id']}", headers=h, json={
            "items": [{"id": item["id"], "received_qty": 1, "unit_price": 42}]})
        assert r.status_code == 422 and "can't go below" in r.text, r.text
        assert await paid(g1) == total

        # Open bills: only the other vendor's GRN is left.
        r = await c.get(f"{API}/finance/open-bills", headers=_token(w.b.user, w.b.company, ["finance.view"]))
        assert r.status_code == 200, r.text
        ids = {b["id"] for b in r.json()["data"]}
        assert g_o["id"] in ids and g1["id"] not in ids and g2["id"] not in ids

        # Reports work out the balance as total − paid even when the stored one is stale (D-194).
        await conn.execute(text("UPDATE purchase_entries SET balance_amount = 0 WHERE id = :i"), {"i": g_o["id"]})
        await conn.execute(text("UPDATE purchase_entries SET balance_amount = total_amount WHERE id = :i"), {"i": g1["id"]})
        ageing = (await c.get(f"{API}/reports/vendor-payable-ageing", headers=h)).json()["data"]
        nums = {row["entry_number"]: Decimal(str(row["balance_amount"])) for row in ageing}
        assert nums.get(g_o["entry_number"]) == total and g1["entry_number"] not in nums
        summary = (await c.get(f"{API}/reports/purchase-summary?from_date={TODAY}&to_date={TODAY}", headers=h)).json()["data"]
        by_name = {row["vendor_name"]: Decimal(str(row["outstanding"])) for row in summary}
        assert by_name[f"QA VPAY V {tag}"] == 0 and by_name[f"QA VPAY O {tag}"] == total
        e = (await c.get(f"{API}/purchase/entries/{g_o['id']}", headers=h)).json()["data"]
        assert Decimal(e["balance_amount"]) == total

        for qs in ("page=0", "page_size=0", "page_size=5000"):
            assert (await c.get(f"{API}/finance/vendor-payments?{qs}", headers=h)).status_code == 422, qs

        # Another company can't read it, pay this company's GRN, or see its open bills.
        assert (await c.get(f"{API}/finance/vendor-payments/{d['id']}", headers=w.A)).status_code == 404
        r = await c.post(f"{API}/finance/vendor-payments", headers=w.A, json={
            "vendor_id": other, "payment_date": TODAY, "amount": 5,
            "allocations": [{"purchase_entry_id": g_o["id"], "allocated_amount": 5}]})
        assert r.status_code == 404
        r = await c.get(f"{API}/finance/open-bills", headers=w.A)
        assert r.status_code in (200, 403) and g_o["id"] not in {b["id"] for b in (r.json().get("data") or [])}
    _run(check, http=True)
