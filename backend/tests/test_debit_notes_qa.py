"""Debit note QA fixes (pages 72-73): a debit note against a GRN can't be more than
the GRN still owes, and once saved the GRN owes that much less everywhere —
GRN detail, open bills, vendor payments, payable ageing and the edit guard.

Run: python -m pytest tests/test_debit_notes_qa.py -q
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


def test_debit_note_reduces_only_what_is_owed():
    async def check(c, conn, w):
        h = _token(w.b.user, w.b.company)
        tag = uuid.uuid4().hex[:6]
        product, variant, unit = (await conn.execute(text(
            "SELECT p.id, v.id, p.unit_id FROM products p JOIN product_variants v ON v.product_id = p.id "
            "WHERE p.company_id = :c AND p.unit_id IS NOT NULL LIMIT 1"), {"c": w.b.company})).one()

        async def vendor(code):
            r = await c.post(f"{API}/purchase/vendors", headers=h, json={
                "code": f"{code}{tag}", "name": f"QA DN {code} {tag}",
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
            return r.json()["data"]

        ven, other = await vendor("V"), await vendor("O")
        g1, g_o = await grn(ven), await grn(other)
        total = Decimal(g1["total_amount"])
        base = {"vendor_id": ven, "purchase_entry_id": g1["id"], "debit_note_date": TODAY, "reason": "QA short supply",
                "total_amount": 42}

        def dn(**b):
            return c.post(f"{API}/finance/debit-notes", headers=h, json={**base, **b})

        async def owed():
            return Decimal((await c.get(f"{API}/purchase/entries/{g1['id']}", headers=h)).json()["data"]["balance_amount"])

        async def count():
            return (await conn.execute(text("SELECT count(*) FROM debit_notes WHERE vendor_id = :v"), {"v": ven})).scalar()

        # Refused, and nothing is saved or taken off.
        for b in (
            {"total_amount": 0}, {"total_amount": -42}, {"total_amount": float(total) + 1},
            {"purchase_entry_id": g_o["id"]}, {"debit_note_date": "2000-01-01"},
            {"reason": "R" * 600}, {"notes": "n" * 6000}, {"total_amount": 1e15, "purchase_entry_id": None},
        ):
            r = await dn(**b)
            assert r.status_code == 422, (b, r.status_code, r.text[:200])
        assert (await dn(purchase_entry_id=str(uuid.uuid4()))).status_code == 404
        assert (await dn(vendor_id=str(uuid.uuid4()), purchase_entry_id=None)).status_code == 404
        assert await count() == 0 and await owed() == total

        # Against the GRN: it owes ₹42 less everywhere.
        r = await dn()
        assert r.status_code == 201, r.text
        d = r.json()["data"]
        assert d["entry_number"] == g1["entry_number"]
        assert await owed() == total - 42
        bills = (await c.get(f"{API}/finance/open-bills?vendor_id={ven}", headers=h)).json()["data"]
        assert [Decimal(b["balance_amount"]) for b in bills] == [total - 42]
        ageing = (await c.get(f"{API}/reports/vendor-payable-ageing", headers=h)).json()["data"]
        assert {row["entry_number"]: Decimal(str(row["balance_amount"])) for row in ageing}.get(g1["entry_number"]) == total - 42

        # A GRN edit can't take its value below paid + debited.
        item = g1["items"][0]
        r = await c.put(f"{API}/purchase/entries/{g1['id']}", headers=h, json={
            "items": [{"id": item["id"], "received_qty": 0.5, "unit_price": 42}]})
        assert r.status_code == 422 and "debit notes" in r.text and "can't go below" in r.text, r.text

        # A payment can take only the rest; that settles the GRN; it can't be debited further.
        pay = {"vendor_id": ven, "payment_date": TODAY, "payment_mode": "neft"}
        r = await c.post(f"{API}/finance/vendor-payments", headers=h, json={**pay, "amount": float(total), "allocations": [
            {"purchase_entry_id": g1["id"], "allocated_amount": float(total)}]})
        assert r.status_code == 422 and "left to pay" in r.text, r.text
        rest = float(total - 42)
        r = await c.post(f"{API}/finance/vendor-payments", headers=h, json={**pay, "amount": rest, "allocations": [
            {"purchase_entry_id": g1["id"], "allocated_amount": rest}]})
        assert r.status_code == 201, r.text
        e = (await c.get(f"{API}/purchase/entries/{g1['id']}", headers=h)).json()["data"]
        assert e["payment_status"] == "paid" and Decimal(e["balance_amount"]) == 0
        assert g1["id"] not in {b["id"] for b in (await c.get(f"{API}/finance/open-bills", headers=h)).json()["data"]}
        r = await dn(total_amount=1)
        assert r.status_code == 422, r.text

        # On account (no GRN): saved; the ledger shows both.
        r = await dn(purchase_entry_id=None, total_amount=100)
        assert r.status_code == 201, r.text
        ledger = (await c.get(f"{API}/finance/ledger/vendor/{ven}", headers=h)).json()["data"]
        assert sum(1 for x in ledger if x["doc_type"] == "DebitNote") == 2

        for qs in ("page=0", "page_size=0", "page_size=5000"):
            assert (await c.get(f"{API}/finance/debit-notes?{qs}", headers=h)).status_code == 422, qs

        # Another company can't read it or debit this company's GRN.
        assert (await c.get(f"{API}/finance/debit-notes/{d['id']}", headers=w.A)).status_code == 404
        r = await c.post(f"{API}/finance/debit-notes", headers=w.A, json={**base, "vendor_id": other, "purchase_entry_id": g_o["id"]})
        assert r.status_code == 404
    _run(check, http=True)
