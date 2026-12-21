"""Bill to Bill and Voucher (102).

A receipt settles the customer's opening balance first, then the open
invoices oldest first; part of it can stay as an advance. Every line can be
edited, but none can take more than it still owes, and the opening balance
line no more than what's left of it. A settlement discount on a bill closes
it with a credit note without GST. Vendor payments (Voucher) mirror this
over GRNs and the vendor's opening balance, with a debit note for a discount
taken. Advances can be applied to bills later. Money in and out is counted
per cash or bank account.

Run: python -m pytest tests/test_bill_to_bill.py -q
"""
import uuid
from datetime import timedelta
from decimal import Decimal

from sqlalchemy import text

from app.core.security import create_access_token
from app.utils.dates import business_today
from tests.test_tenant_rls import API, _run

D = Decimal
TODAY = business_today()
PERMS = ["sales.view", "sales.create", "sales.edit", "purchase.view", "purchase.create", "purchase.edit",
         "finance.view", "finance.create", "admin.settings"]


def _token(user, company, perms=PERMS):
    tok = create_access_token({"sub": str(user), "company_id": str(company), "email": "t", "permissions": perms})
    return {"Authorization": f"Bearer {tok}"}


def _refused(r, code):
    assert r.status_code == 422 and r.json()["error"]["code"] == code, r.text


async def _accounts(c, h, tag):
    r = await c.post(f"{API}/admin/bank-accounts", headers=h, json={
        "name": f"HDFC {tag}", "kind": "bank", "bank_name": "HDFC", "account_number": "5010001234",
        "ifsc": "HDFC0001234"})
    assert r.status_code == 201, r.text
    bank = r.json()["data"]["id"]
    accts = (await c.get(f"{API}/admin/bank-accounts", headers=h)).json()["data"]
    cash = next((a["id"] for a in accts if a["kind"] == "cash"), None)
    if cash is None:
        r = await c.post(f"{API}/admin/bank-accounts", headers=h, json={"name": f"Cash {tag}", "kind": "cash"})
        cash = r.json()["data"]["id"]
    return bank, cash


def test_bill_to_bill_receipts(monkeypatch):
    from app.api.v1.endpoints import documents
    printed = []

    def fake_render(company, doc):
        printed.append(doc)
        return b"%PDF-1.4 test"
    monkeypatch.setattr(documents, "render_business_document_pdf", fake_render)

    async def check(c, conn, w):
        h = _token(w.b.user, w.b.company)
        tag = uuid.uuid4().hex[:6].upper()
        co = w.b.company
        bank, cash = await _accounts(c, h, tag)
        r = await c.post(f"{API}/sales/customers", headers=h, json={
            "code": f"B{tag}", "legal_name": f"QA B2B {tag}", "receivable_opening_balance": 500, "credit_days": 30})
        assert r.status_code == 201, r.text
        cust = r.json()["data"]["id"]
        r = await c.post(f"{API}/sales/customers", headers=h, json={"code": f"O{tag}", "legal_name": f"QA Other {tag}"})
        other = r.json()["data"]["id"]

        async def invoice(n, days_ago, amount, customer=cust):
            i = uuid.uuid4()
            d = TODAY - timedelta(days=days_ago)
            await conn.execute(text(
                "INSERT INTO invoices (id, company_id, invoice_number, customer_id, invoice_date, due_date, status, "
                "subtotal, taxable_amount, total_amount, paid_amount, balance_amount) "
                "VALUES (:i, :c, :n, :cu, :d, :due, 'unpaid', :a, :a, :a, 0, :a)"),
                {"i": i, "c": co, "n": f"QB{tag}{n}", "cu": customer, "d": d, "due": d + timedelta(days=30), "a": amount})
            return str(i)
        # Made out of date order: the grid must still be oldest first.
        inv2 = await invoice(2, 40, 2000)
        inv1 = await invoice(6, 70, 1000)
        inv3 = await invoice(3, 5, 3000)
        inv_future = await invoice(4, -3, 700)        # dated after today's receipt
        inv_other = await invoice(9, 10, 900, other)
        cancelled = await invoice(8, 15, 111)        # never owed: not in the grid, ageing or ledger
        await conn.execute(text("UPDATE invoices SET status = 'cancelled' WHERE id = :i"), {"i": cancelled})

        # 1. The grid: opening balance first, then invoices oldest first.
        r = await c.get(f"{API}/finance/bill-to-bill/{cust}", headers=h)
        assert r.status_code == 200, r.text
        b2b = r.json()["data"]
        assert [x["kind"] for x in b2b["rows"]] == ["opening", "bill", "bill", "bill", "bill"]
        assert [x["number"] for x in b2b["rows"][1:]] == [f"QB{tag}6", f"QB{tag}2", f"QB{tag}3", f"QB{tag}4"]
        assert D(b2b["outstanding"]) == 500 + 1000 + 2000 + 3000 + 700
        assert b2b["rows"][1]["overdue_days"] == 40 and b2b["rows"][3]["overdue_days"] == 0

        # 2. FIFO preview: opening first, then oldest; invoices after the date left out; rest an advance.
        async def preview(amount, on=TODAY):
            r = await c.post(f"{API}/finance/payments/fifo-preview", headers=h,
                             json={"party_id": cust, "amount": amount, "payment_date": on.isoformat()})
            assert r.status_code == 200, r.text
            return r.json()["data"]
        p = await preview(2200)
        assert [(x["number"], D(x["take"])) for x in p["lines"]] == [
            ("Opening balance", 500), (f"QB{tag}6", 1000), (f"QB{tag}2", 700), (f"QB{tag}3", 0)]
        assert D(p["applied"]) == 2200 and D(p["advance"]) == 0
        p = await preview(7000)
        assert D(p["applied"]) == 6500 and D(p["advance"]) == 500
        p = await preview(600, TODAY - timedelta(days=50))   # only the opening and the 70-day-old invoice
        assert [x["number"] for x in p["lines"]] == ["Opening balance", f"QB{tag}6"]

        # 3. Refusals.
        def receipt(allocs, amount=2200, **kw):
            return c.post(f"{API}/finance/payments", headers=h, json={
                "customer_id": cust, "payment_date": TODAY.isoformat(), "amount": amount, "payment_mode": "neft",
                "bank_account_id": bank, "allocations": allocs, **kw})
        _refused(await receipt([{"kind": "opening", "allocated_amount": 501}]), "OVER_OPENING")
        _refused(await receipt([{"invoice_id": inv1, "allocated_amount": 900, "discount_amount": 101}]), "OVER_ALLOCATED")
        _refused(await receipt([{"invoice_id": inv_other, "allocated_amount": 10}]), "WRONG_CUSTOMER")
        _refused(await receipt([{"invoice_id": inv_future, "allocated_amount": 10}]), "BAD_DATE")
        _refused(await receipt([], payment_mode="cash"), "WRONG_ACCOUNT")
        _refused(await receipt([], bank_account_id=cash), "WRONG_ACCOUNT")
        r = await receipt([{"kind": "opening", "allocated_amount": 100}, {"kind": "opening", "allocated_amount": 100}])
        assert r.status_code == 422
        r = await receipt([{"kind": "opening", "invoice_id": inv1, "allocated_amount": 100}])
        assert r.status_code == 422
        assert (await c.post(f"{API}/finance/payments", headers=h, json={
            "customer_id": cust, "payment_date": TODAY.isoformat(), "amount": 100,
            "bank_account_id": str(uuid.uuid4())})).status_code == 404

        # 4. A part payment as the preview split it, with a settlement discount on the oldest bill.
        r = await receipt([{"kind": "opening", "allocated_amount": 500},
                           {"invoice_id": inv1, "allocated_amount": 950, "discount_amount": 50},
                           {"invoice_id": inv2, "allocated_amount": 700}], amount=2200, reference="UTR123")
        assert r.status_code == 201, r.text
        pay = r.json()["data"]
        assert D(pay["applied_amount"]) == 2150 and D(pay["advance_amount"]) == 50
        assert D(pay["discount_amount"]) == 50 and pay["bank_account_id"] == bank and pay["bank_account"] == f"HDFC {tag}"
        assert {a["kind"] for a in pay["allocations"]} == {"opening", "bill"}
        b2b = (await c.get(f"{API}/finance/bill-to-bill/{cust}", headers=h)).json()["data"]
        # Opening and the oldest invoice are settled; the part-paid one is left open.
        assert [x["number"] for x in b2b["rows"]] == [f"QB{tag}2", f"QB{tag}3", f"QB{tag}4"]
        assert D(b2b["rows"][0]["balance"]) == 1300 and D(b2b["rows"][0]["paid"]) == 700
        assert D(b2b["advances"]) == 50
        inv = (await conn.execute(text("SELECT status, paid_amount, balance_amount FROM invoices WHERE id = :i"),
                                  {"i": inv1})).one()
        assert inv.status == "paid" and inv.paid_amount == 950 and inv.balance_amount == 0
        # The discount is a credit note with no GST, all of it on the invoice.
        cn = (await conn.execute(text(
            "SELECT taxable_amount, cgst_amount + sgst_amount + igst_amount AS gst, total_amount, applied_amount, "
            "invoice_id, payment_id FROM credit_notes WHERE payment_id = :p"), {"p": pay["id"]})).one()
        assert cn.taxable_amount == 0 and cn.gst == 0 and cn.total_amount == 50 and cn.applied_amount == 50
        assert str(cn.invoice_id) == inv1
        # The receipt prints its opening line, each invoice with its discount, and the account.
        r = await c.get(f"{API}/documents/payments/{pay['id']}/pdf", headers=h)
        assert r.status_code == 200, r.text
        doc = printed[-1]
        assert [ln["description"] for ln in doc["lines"]] == [
            "Against opening balance", f"Against invoice QB{tag}6", f"Against invoice QB{tag}2"]
        assert "Settlement discount" in (doc["lines"][1]["sub"] or "") and doc["lines"][2]["sub"] is None
        assert ("Received into", f"HDFC {tag}") in doc["meta"]
        assert any(t[0] == "Advance (not applied)" for t in doc["totals"])
        assert any(t[0] == "Settlement discount" for t in doc["totals"])
        # The opening balance is used up now.
        _refused(await receipt([{"kind": "opening", "allocated_amount": 1}], amount=10), "OVER_OPENING")
        # It can't be lowered below what's been received on it.
        _refused(await c.patch(f"{API}/sales/customers/{cust}", headers=h, json={"receivable_opening_balance": 400}),
                 "OPENING_BELOW_PAID")

        # 5. The ledger starts from the opening balance and ends at what's owed.
        ledger = (await c.get(f"{API}/finance/ledger/customer/{cust}", headers=h)).json()["data"]
        assert ledger[0]["description"] == "Opening balance" and D(ledger[0]["debit"]) == 500
        assert D(ledger[-1]["balance"]) == 500 + 6700 - 2200 - 50
        later = (await c.get(f"{API}/finance/ledger/customer/{cust}", headers=h,
                             params={"from_date": (TODAY - timedelta(days=50)).isoformat()})).json()["data"]
        assert later[0]["description"] == "Brought forward" and D(later[0]["balance"]) == 1500
        assert D(later[-1]["balance"]) == D(ledger[-1]["balance"])

        # 6. Advances: the ₹50 left over, applied later to any invoice (even one dated after it).
        adv = (await c.get(f"{API}/finance/advances", headers=h, params={"party_id": cust})).json()["data"]
        assert [(a["number"], D(a["unapplied"])) for a in adv] == [(pay["payment_number"], 50)]
        apply = f"{API}/finance/payments/{pay['id']}/apply"
        _refused(await c.post(apply, headers=h, json={"lines": [{"bill_id": inv3, "amount": 51}]}), "OVER_APPLIED")
        _refused(await c.post(apply, headers=h, json={"lines": [{"bill_id": inv_other, "amount": 10}]}), "WRONG_CUSTOMER")
        r = await c.post(apply, headers=h, json={"lines": [{"bill_id": inv_future, "amount": 30}, {"bill_id": inv2, "amount": 20}]})
        assert r.status_code == 200, r.text
        assert D(r.json()["data"]["advance_amount"]) == 0
        r = await c.post(apply, headers=h, json={"lines": [{"bill_id": inv2, "amount": 20}]})
        _refused(r, "OVER_APPLIED")
        assert (await c.get(f"{API}/finance/advances", headers=h, params={"party_id": cust})).json()["data"] == []
        inv = (await conn.execute(text("SELECT paid_amount, balance_amount FROM invoices WHERE id = :i"), {"i": inv2})).one()
        assert inv.paid_amount == 720 and inv.balance_amount == 1280

        # 7. Receivables ageing.
        rec = (await c.get(f"{API}/finance/receivables", headers=h)).json()["data"]
        row = next(x for x in rec if x["party_id"] == cust)
        assert D(row["opening"]) == 0 and row["bills"] == 3
        assert D(row["d1_30"]) == 1280 and D(row["not_due"]) == 3000 + 670 and D(row["outstanding"]) == 4950
        assert D(row["net"]) == 4950

        # 8. Cash & bank: the receipt went into the bank account.
        cb = (await c.get(f"{API}/finance/cash-bank", headers=h)).json()["data"]
        acct = next(x for x in cb if x["id"] == bank)
        assert D(acct["money_in"]) == 2200 and D(acct["balance"]) == 2200 and acct["count"] == 1
        tx = (await c.get(f"{API}/finance/cash-bank/transactions", headers=h, params={"account_id": bank})).json()["data"]
        assert [(t["direction"], t["number"], D(t["running"])) for t in tx] == [("in", pay["payment_number"], 2200)]

        # 9. Another company sees none of it.
        assert (await c.get(f"{API}/finance/bill-to-bill/{cust}", headers=w.A)).status_code == 404
        assert (await c.post(f"{API}/finance/payments/fifo-preview", headers=w.A, json={
            "party_id": cust, "amount": 10, "payment_date": TODAY.isoformat()})).status_code == 404
        assert (await c.post(apply, headers=w.A, json={"lines": [{"bill_id": inv3, "amount": 1}]})).status_code == 404
        assert all(x["party_id"] != cust for x in (await c.get(f"{API}/finance/receivables", headers=w.A)).json()["data"])
        assert all(x["id"] != bank for x in (await c.get(f"{API}/finance/cash-bank", headers=w.A)).json()["data"])
        assert (await c.get(f"{API}/finance/cash-bank/transactions", headers=w.A,
                            params={"account_id": bank})).status_code == 404
        assert (await c.post(f"{API}/finance/payments", headers=w.A, json={
            "customer_id": cust, "payment_date": TODAY.isoformat(), "amount": 10})).status_code == 404
        # A finance-less user can't read it.
        nh = _token(w.b.user, w.b.company, ["sales.view"])
        assert (await c.get(f"{API}/finance/bill-to-bill/{cust}", headers=nh)).status_code == 403
    _run(check, http=True)


def test_voucher_vendor_payments():
    async def check(c, conn, w):
        h = _token(w.b.user, w.b.company)
        tag = uuid.uuid4().hex[:6].upper()
        co = w.b.company
        bank, cash = await _accounts(c, h, tag)

        async def vendor(code, opening=0):
            r = await c.post(f"{API}/purchase/vendors", headers=h, json={
                "code": f"{code}{tag}", "name": f"QA VCH {code} {tag}", "payment_terms": 15,
                "payable_opening_balance": opening,
                "contacts": [{"name": "QA Contact", "phone": "9876543210", "is_primary": True}]})
            assert r.status_code == 201, r.text
            return r.json()["data"]
        v = await vendor("V", 300)
        assert D(v["payable_opening_balance"]) == 300
        ven, other = v["id"], (await vendor("O"))["id"]

        async def grn(n, days_ago, amount, vendor_id=ven, status="confirmed"):
            i = uuid.uuid4()
            await conn.execute(text(
                "INSERT INTO purchase_entries (id, company_id, entry_number, vendor_id, warehouse_id, entry_date, status, "
                "invoice_number, taxable_amount, total_amount, paid_amount, balance_amount, payment_status) "
                "VALUES (:i, :c, :n, :v, :w, :d, :s, :b, :a, :a, 0, :a, 'unpaid')"),
                {"i": i, "c": co, "n": f"QG{tag}{n}", "v": vendor_id, "w": w.b.wh, "d": TODAY - timedelta(days=days_ago),
                 "s": status, "b": f"VB-{n}", "a": amount})
            return str(i)
        g2 = await grn(2, 20, 800)
        g1 = await grn(1, 60, 400)
        await grn(5, 1, 999, status="draft")          # not payable, not listed
        g_other = await grn(9, 5, 100, other)

        vch = (await c.get(f"{API}/finance/voucher/{ven}", headers=h)).json()["data"]
        assert [x["number"] for x in vch["rows"]] == ["Opening balance", f"QG{tag}1", f"QG{tag}2"]
        assert vch["rows"][1]["reference"] == "VB-1" and vch["rows"][1]["overdue_days"] == 45
        assert D(vch["outstanding"]) == 1500
        p = (await c.post(f"{API}/finance/vendor-payments/fifo-preview", headers=h, json={
            "party_id": ven, "amount": 1000, "payment_date": TODAY.isoformat()})).json()["data"]
        assert [(x["number"], D(x["take"])) for x in p["lines"]] == [
            ("Opening balance", 300), (f"QG{tag}1", 400), (f"QG{tag}2", 300)]

        def pay(allocs, amount=1000, **kw):
            return c.post(f"{API}/finance/vendor-payments", headers=h, json={
                "vendor_id": ven, "payment_date": TODAY.isoformat(), "amount": amount, "payment_mode": "cash",
                "bank_account_id": cash, "allocations": allocs, **kw})
        _refused(await pay([{"kind": "opening", "allocated_amount": 301}]), "OVER_OPENING")
        _refused(await pay([{"purchase_entry_id": g1, "allocated_amount": 390, "discount_amount": 11}]), "OVER_ALLOCATED")
        _refused(await pay([{"purchase_entry_id": g_other, "allocated_amount": 10}]), "WRONG_VENDOR")
        _refused(await pay([], bank_account_id=bank), "WRONG_ACCOUNT")

        r = await pay([{"kind": "opening", "allocated_amount": 300},
                       {"purchase_entry_id": g1, "allocated_amount": 380, "discount_amount": 20},
                       {"purchase_entry_id": g2, "allocated_amount": 300}])
        assert r.status_code == 201, r.text
        vp = r.json()["data"]
        assert D(vp["applied_amount"]) == 980 and D(vp["advance_amount"]) == 20 and D(vp["discount_amount"]) == 20
        dn = (await conn.execute(text(
            "SELECT total_amount, purchase_entry_id FROM debit_notes WHERE vendor_payment_id = :p"), {"p": vp["id"]})).one()
        assert dn.total_amount == 20 and str(dn.purchase_entry_id) == g1
        e1 = (await conn.execute(text("SELECT payment_status, paid_amount, balance_amount FROM purchase_entries WHERE id = :i"),
                                 {"i": g1})).one()
        assert e1.payment_status == "paid" and e1.paid_amount == 380 and e1.balance_amount == 0
        vch = (await c.get(f"{API}/finance/voucher/{ven}", headers=h)).json()["data"]
        assert [(x["number"], D(x["balance"])) for x in vch["rows"]] == [(f"QG{tag}2", 500)]
        assert D(vch["advances"]) == 20
        _refused(await c.patch(f"{API}/purchase/vendors/{ven}", headers=h, json={"payable_opening_balance": 299}),
                 "OPENING_BELOW_PAID")
        r = await c.patch(f"{API}/purchase/vendors/{ven}", headers=h, json={"payable_opening_balance": 350})
        assert r.status_code == 200 and D(r.json()["data"]["payable_opening_balance"]) == 350, r.text

        # Advance applied later.
        apply = f"{API}/finance/vendor-payments/{vp['id']}/apply"
        _refused(await c.post(apply, headers=h, json={"lines": [{"bill_id": g2, "amount": 21}]}), "OVER_APPLIED")
        r = await c.post(apply, headers=h, json={"lines": [{"bill_id": g2, "amount": 20}]})
        assert r.status_code == 200, r.text
        adv = (await c.get(f"{API}/finance/advances", headers=h, params={"side": "vendor", "party_id": ven})).json()["data"]
        assert adv == []

        # Payables ageing and the ledger.
        pa = (await c.get(f"{API}/finance/payables", headers=h)).json()["data"]
        row = next(x for x in pa if x["party_id"] == ven)
        assert D(row["opening"]) == 50 and row["bills"] == 1 and D(row["d1_30"]) == 480 and D(row["outstanding"]) == 530
        ledger = (await c.get(f"{API}/finance/ledger/vendor/{ven}", headers=h)).json()["data"]
        assert ledger[0]["description"] == "Opening balance" and D(ledger[0]["credit"]) == 350
        assert D(ledger[-1]["balance"]) == 350 + 1200 - 1000 - 20

        # Cash went out of the cash account.
        cb = (await c.get(f"{API}/finance/cash-bank", headers=h)).json()["data"]
        acct = next(x for x in cb if x["id"] == cash)
        assert D(acct["money_out"]) >= 1000

        # Isolation.
        assert (await c.get(f"{API}/finance/voucher/{ven}", headers=w.A)).status_code == 404
        assert (await c.post(apply, headers=w.A, json={"lines": [{"bill_id": g2, "amount": 1}]})).status_code == 404
        assert all(x["party_id"] != ven for x in (await c.get(f"{API}/finance/payables", headers=w.A)).json()["data"])
        assert all(a["party_id"] != ven for a in (await c.get(
            f"{API}/finance/advances", headers=w.A, params={"side": "vendor"})).json()["data"])
    _run(check, http=True)
