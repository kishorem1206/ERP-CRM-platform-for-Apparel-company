"""Vendor and customer QA fixes (pages 18–22).

Run one test at a time: python -m pytest tests/test_partners_qa.py::<test> -q
"""
import uuid

from tests.test_reports_qa import _token
from tests.test_tenant_rls import API, _run

CONTACT = [{"name": "QA Contact", "phone": "9876543210", "is_primary": True}]


def test_vendor_details_are_checked():
    """Pages 18–19: lengths and formats are checked (never a 500); codes are unique ignoring case;
    search takes % and _ literally; pages are bounded."""
    async def check(c, conn, w):
        h = _token(w.b.user, w.b.company, ["purchase.view", "purchase.create", "purchase.edit"])
        tag = uuid.uuid4().hex[:5].upper()
        new = lambda **kw: c.post(f"{API}/purchase/vendors", headers=h, json={"contacts": CONTACT, **kw})  # noqa: E731
        for kw in ({"code": "  "}, {"code": "C" * 31}, {"code": f"V{tag}1", "name": "N" * 301},
                   {"code": f"V{tag}2", "gstin": "GST1800BGSJJ"}, {"code": f"V{tag}3", "pan": "ABC123"},
                   {"code": f"V{tag}4", "payment_terms": -1}, {"code": f"V{tag}5", "payment_terms": 400},
                   {"code": f"V{tag}6", "pincode": "60AB01"},
                   {"code": f"V{tag}7", "contacts": [{"name": "X", "phone": "call me", "is_primary": True}]},
                   {"code": f"V{tag}8", "contacts": [{"name": "X", "phone": "9876543210", "email": "nope", "is_primary": True}]},
                   {"code": f"V{tag}9", "bank_details": [{"ifsc": "SBI12"}]},
                   {"code": f"V{tag}10", "gstin": "33AAAQA1234B1Z5", "pan": "ZZZZZ9999Z"}):
            r = await new(**kw)
            assert r.status_code == 422, (kw, r.status_code, r.text[:200])
        r = await new(code=f"QV{tag}", name=f"QA Vendor {tag}", gstin="33aaaqa1234b1z5", pan="AAAQA1234B",
                      pincode="641601", bank_details=[{"bank_name": "SBI", "account_number": "1234567890", "ifsc": "sbin0001234"}])
        assert r.status_code == 201, r.text
        v = r.json()["data"]
        assert v["gstin"] == "33AAAQA1234B1Z5" and v["bank_details"][0]["ifsc"] == "SBIN0001234", v
        assert (await new(code=f" qv{tag.lower()} ")).status_code == 409
        assert (await c.patch(f"{API}/purchase/vendors/{v['id']}", headers=h, json={"gstin": "BAD"})).status_code == 422
        assert (await c.patch(f"{API}/purchase/vendors/{v['id']}", headers=h, json={"payment_terms": 400})).status_code == 422
        r = await c.get(f"{API}/purchase/vendors", headers=h, params={"search": "%", "active_only": "false"})
        assert r.status_code == 200 and r.json()["meta"]["total"] == 0, r.json()["meta"]
        assert (await c.get(f"{API}/purchase/vendors", headers=h, params={"page_size": 5000})).status_code == 422
    _run(check, http=True)


def test_customer_details_are_checked():
    """Pages 20–22: lengths, formats and ranges are checked on create and edit (never a 500); the
    customer type is real on edit too; address state codes agree with the GSTIN; codes are unique
    ignoring case; search takes % literally; pages are bounded."""
    async def check(c, conn, w):
        h = _token(w.b.user, w.b.company, ["sales.view", "sales.create", "sales.edit"])
        tag = uuid.uuid4().hex[:5].upper()
        n = iter(range(100))
        new = lambda **kw: c.post(f"{API}/sales/customers", headers=h, json={  # noqa: E731
            "code": f"C{tag}{next(n)}", "legal_name": f"QA Cust {tag}", **kw})
        for kw in ({"code": "  "}, {"code": "C" * 31}, {"legal_name": "  "}, {"legal_name": "N" * 301},
                   {"pan": "ABC123"}, {"mobile": "call me"}, {"email": "nope"}, {"credit_limit": -1},
                   {"credit_days": -1}, {"discount_percent": 150}, {"tds_percent": -1}, {"customer_rating": 9},
                   {"addresses": [{"line1": "x", "pincode": "60AB01"}]},
                   {"gstin": "33AAAQA1234B1Z5", "addresses": [{"line1": "x", "state_code": 29}]},
                   {"gstin": "33AAAQA1234B1Z5", "pan": "ZZZZZ9999Z"}, {"customer_type": "martian"}):
            r = await new(**kw)
            assert r.status_code == 422, (kw, r.status_code, r.text[:200])
        r = await new(code=f"QC{tag}", gstin="33aaaqa1234b1z5", pan="aaaqa1234b", mobile="+91 98765-43210",
                      addresses=[{"line1": "1 Main St", "state_code": 33, "pincode": "641601", "is_default": True}])
        assert r.status_code == 201, r.text
        cust = r.json()["data"]
        assert cust["gstin"] == "33AAAQA1234B1Z5" and cust["pan"] == "AAAQA1234B", cust
        assert (await new(code=f" qc{tag.lower()} ")).status_code == 409
        for body in ({"customer_type": "martian"}, {"discount_percent": 500}, {"email": "nope"}, {"legal_name": ""}):
            r = await c.patch(f"{API}/sales/customers/{cust['id']}", headers=h, json=body)
            assert r.status_code == 422, (body, r.status_code)
        r = await c.get(f"{API}/sales/customers", headers=h, params={"search": "%", "active_only": "false"})
        assert r.json()["meta"]["total"] == 0, r.json()["meta"]
        assert (await c.get(f"{API}/sales/customers", headers=h, params={"page_size": 5000})).status_code == 422
    _run(check, http=True)


def test_purchase_lists_search_and_bounds():
    """Pages 29–32: PO and GRN lists refuse unknown statuses and unbounded pages, and can be searched by
    number, the vendor's name (and, for GRNs, the vendor's invoice number) with % taken literally."""
    from sqlalchemy import text

    async def check(c, conn, w):
        h = _token(w.b.user, w.b.company, ["purchase.view", "purchase.create"])
        tag = uuid.uuid4().hex[:5].upper()
        r = await c.post(f"{API}/purchase/vendors", headers=h, json={"code": f"PV{tag}", "name": f"QA Zebra Mills {tag}", "contacts": CONTACT})
        ven = r.json()["data"]["id"]
        other = (await c.post(f"{API}/purchase/vendors", headers=h, json={"code": f"PW{tag}", "name": f"QA Other {tag}", "contacts": CONTACT})).json()["data"]["id"]
        product, unit = (await conn.execute(text(
            "SELECT id, unit_id FROM products WHERE company_id = :c AND unit_id IS NOT NULL LIMIT 1"), {"c": w.b.company})).one()
        po = lambda v: c.post(f"{API}/purchase/orders", headers=h, json={  # noqa: E731
            "vendor_id": v, "warehouse_id": str(w.b.wh), "order_date": "2026-12-01",
            "items": [{"product_id": str(product), "unit_id": str(unit), "ordered_qty": 1, "unit_price": 10}]})
        mine = (await po(ven)).json()["data"]
        await po(other)
        r = await c.post(f"{API}/purchase/entries", headers=h, json={
            "vendor_id": ven, "warehouse_id": str(w.b.wh), "entry_date": "2026-12-01", "invoice_number": f"INV-{tag}",
            "invoice_date": "2026-12-01",
            "items": [{"product_id": str(product), "unit_id": str(unit), "received_qty": 1, "accepted_qty": 1, "unit_price": 10}]})
        grn = r.json()["data"]

        for path in ("orders", "entries"):
            assert (await c.get(f"{API}/purchase/{path}", headers=h, params={"status": "banana"})).status_code == 422
            assert (await c.get(f"{API}/purchase/{path}", headers=h, params={"page_size": 1000})).status_code == 422
            assert (await c.get(f"{API}/purchase/{path}", headers=h, params={"page": 0})).status_code == 422
        ids = lambda r: {x["id"] for x in r.json()["data"]}  # noqa: E731
        assert ids(await c.get(f"{API}/purchase/orders", headers=h, params={"search": mine["po_number"]})) == {mine["id"]}
        assert ids(await c.get(f"{API}/purchase/orders", headers=h, params={"search": f"zebra mills {tag}"})) == {mine["id"]}
        assert ids(await c.get(f"{API}/purchase/orders", headers=h, params={"search": "%"})) == set()
        assert ids(await c.get(f"{API}/purchase/orders", headers=h, params={"vendor_id": other})) != {mine["id"]}
        for term in (grn["entry_number"], f"inv-{tag.lower()}", f"Zebra Mills {tag}"):
            assert ids(await c.get(f"{API}/purchase/entries", headers=h, params={"search": term})) == {grn["id"]}, term
        assert ids(await c.get(f"{API}/purchase/entries", headers=h, params={"search": "_"})) == set()
    _run(check, http=True)
