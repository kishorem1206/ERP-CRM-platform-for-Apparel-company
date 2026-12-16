"""Reports QA fixes (page 120, purchase report): each vendor's row shows its debit notes, so
Total − Paid − Debit notes = Payable; draft and cancelled GRNs are left out of every column;
and a period whose From date is after its To date is refused on the dated reports.

Run: python -m pytest tests/test_reports_qa.py -q
"""
import uuid
from decimal import Decimal

from sqlalchemy import text

from app.core.security import create_access_token
from app.utils.dates import business_today
from tests.test_tenant_rls import API, _run

TODAY = business_today().isoformat()
MONTH_START = business_today().replace(day=1).isoformat()
PERMS = ["purchase.view", "purchase.create", "inventory.view", "inventory.receive",
         "finance.view", "finance.create", "reports.view"]


def _token(user, company, perms=PERMS):
    tok = create_access_token({"sub": str(user), "company_id": str(company), "email": "t", "permissions": perms})
    return {"Authorization": f"Bearer {tok}"}


def test_purchase_report_counts_debit_notes_and_skips_dead_grns():
    async def check(c, conn, w):
        h = _token(w.b.user, w.b.company)
        tag = uuid.uuid4().hex[:6]
        product, variant, unit = (await conn.execute(text(
            "SELECT p.id, v.id, p.unit_id FROM products p JOIN product_variants v ON v.product_id = p.id "
            "WHERE p.company_id = :c AND p.unit_id IS NOT NULL LIMIT 1"), {"c": w.b.company})).one()
        r = await c.post(f"{API}/purchase/vendors", headers=h, json={
            "code": f"R{tag}", "name": f"QA Report {tag}",
            "contacts": [{"name": "QA Contact", "phone": "9876543210", "is_primary": True}]})
        assert r.status_code == 201, r.text
        ven = r.json()["data"]["id"]

        async def grn():  # 5 × ₹42 = ₹210 (no GST: the vendor has no GSTIN)
            r = await c.post(f"{API}/purchase/entries", headers=h, json={
                "vendor_id": ven, "warehouse_id": str(w.b.wh), "entry_date": TODAY,
                "invoice_number": f"B{uuid.uuid4().hex[:8]}", "invoice_date": TODAY,
                "items": [{"product_id": str(product), "variant_id": str(variant), "unit_id": str(unit),
                           "received_qty": 5, "accepted_qty": 5, "unit_price": 42}]})
            assert r.status_code == 201, r.text
            return r.json()["data"]

        live, cancelled, draft = await grn(), await grn(), await grn()
        await conn.execute(text("UPDATE purchase_entries SET status = 'cancelled' WHERE id = :i"), {"i": cancelled["id"]})
        await conn.execute(text("UPDATE purchase_entries SET status = 'draft' WHERE id = :i"), {"i": draft["id"]})
        r = await c.post(f"{API}/finance/vendor-payments", headers=h, json={
            "vendor_id": ven, "payment_date": TODAY, "payment_mode": "neft", "amount": 50,
            "allocations": [{"purchase_entry_id": live["id"], "allocated_amount": 50}]})
        assert r.status_code == 201, r.text
        r = await c.post(f"{API}/finance/debit-notes", headers=h, json={
            "vendor_id": ven, "purchase_entry_id": live["id"], "debit_note_date": TODAY,
            "reason": "QA short supply", "total_amount": 20})
        assert r.status_code == 201, r.text

        r = await c.get(f"{API}/reports/purchase-summary?from_date={MONTH_START}&to_date={TODAY}", headers=h)
        assert r.status_code == 200, r.text
        row = next(x for x in r.json()["data"] if x["vendor_name"] == f"QA Report {tag}")
        got = {k: Decimal(str(row[k])) for k in ("total_amount", "paid_amount", "debited_amount", "outstanding")}
        assert row["entry_count"] == 1, row
        assert got == {"total_amount": 210, "paid_amount": 50, "debited_amount": 20, "outstanding": 140}, row
        assert got["total_amount"] - got["paid_amount"] - got["debited_amount"] == got["outstanding"]

        # The default period (no dates) still works; a backwards one is refused on every dated report.
        assert (await c.get(f"{API}/reports/purchase-summary", headers=h)).status_code == 200
        for path in ("purchase-summary", "sales-summary", "gst-summary", "grn-register", "po-register",
                     "invoice-register", "payment-register", "debit-note-register"):
            r = await c.get(f"{API}/reports/{path}?from_date={TODAY}&to_date=2000-01-01", headers=h)
            assert r.status_code == 422 and "From date is after the To date" in r.text, (path, r.status_code, r.text[:200])

        # Another company doesn't see the vendor; no report access is a 403.
        r = await c.get(f"{API}/reports/purchase-summary?from_date={MONTH_START}&to_date={TODAY}", headers=w.A)
        assert r.status_code == 200 and f"QA Report {tag}" not in r.text
        assert (await c.get(f"{API}/reports/purchase-summary",
                            headers=_token(w.b.user, w.b.company, ["purchase.view"]))).status_code == 403
    _run(check, http=True)


def test_purchasing_registers_and_ageing(monkeypatch):
    """Pages 121–123: real statuses only; cancelled documents only when asked for, owing nothing;
    ids to link rows; ageing leaves drafts out and counts days in the business calendar."""
    import datetime as dt

    import app.services.reports as reports_mod

    async def check(c, conn, w):
        h = _token(w.b.user, w.b.company)
        tag = uuid.uuid4().hex[:6]
        product, variant, unit = (await conn.execute(text(
            "SELECT p.id, v.id, p.unit_id FROM products p JOIN product_variants v ON v.product_id = p.id "
            "WHERE p.company_id = :c AND p.unit_id IS NOT NULL LIMIT 1"), {"c": w.b.company})).one()
        r = await c.post(f"{API}/purchase/vendors", headers=h, json={
            "code": f"G{tag}", "name": f"QA Reg {tag}",
            "contacts": [{"name": "QA Contact", "phone": "9876543210", "is_primary": True}]})
        assert r.status_code == 201, r.text
        ven = r.json()["data"]["id"]

        async def grn():  # 5 × ₹42 = ₹210
            r = await c.post(f"{API}/purchase/entries", headers=h, json={
                "vendor_id": ven, "warehouse_id": str(w.b.wh), "entry_date": TODAY,
                "invoice_number": f"B{uuid.uuid4().hex[:8]}", "invoice_date": TODAY,
                "items": [{"product_id": str(product), "variant_id": str(variant), "unit_id": str(unit),
                           "received_qty": 5, "accepted_qty": 5, "unit_price": 42}]})
            assert r.status_code == 201, r.text
            return r.json()["data"]

        live, gone, draft = await grn(), await grn(), await grn()
        await conn.execute(text("UPDATE purchase_entries SET status = 'cancelled' WHERE id = :i"), {"i": gone["id"]})
        await conn.execute(text("UPDATE purchase_entries SET status = 'draft' WHERE id = :i"), {"i": draft["id"]})
        q = f"from_date={MONTH_START}&to_date={TODAY}&vendor_id={ven}"

        # GRN register: cancelled only when asked for, and then owing nothing; ids for links.
        rows = (await c.get(f"{API}/reports/grn-register?{q}", headers=h)).json()["data"]
        assert {x["entry_number"] for x in rows} == {live["entry_number"], draft["entry_number"]}, rows
        assert all(x["id"] for x in rows) and all("debited_amount" in x for x in rows)
        rows = (await c.get(f"{API}/reports/grn-register?{q}&status=cancelled", headers=h)).json()["data"]
        assert [(x["entry_number"], Decimal(str(x["balance_amount"]))) for x in rows] == [(gone["entry_number"], 0)], rows

        # PO register: cancelled only when asked for.
        r = await c.post(f"{API}/purchase/orders", headers=h, json={
            "vendor_id": ven, "warehouse_id": str(w.b.wh), "order_date": TODAY,
            "items": [{"product_id": str(product), "variant_id": str(variant), "unit_id": str(unit),
                       "ordered_qty": 3, "unit_price": 10}]})
        assert r.status_code == 201, r.text
        po = r.json()["data"]
        await conn.execute(text("UPDATE purchase_orders SET status = 'cancelled' WHERE id = :i"), {"i": po["id"]})
        rows = (await c.get(f"{API}/reports/po-register?{q}", headers=h)).json()["data"]
        assert po["po_number"] not in {x["po_number"] for x in rows}
        rows = (await c.get(f"{API}/reports/po-register?{q}&status=cancelled", headers=h)).json()["data"]
        assert [x["po_number"] for x in rows] == [po["po_number"]] and rows[0]["id"] == po["id"]

        # Only real statuses.
        for path, st in (("po-register", "completed"), ("po-register", "partially_received"), ("grn-register", "nonsense")):
            r = await c.get(f"{API}/reports/{path}?{q}&status={st}", headers=h)
            assert r.status_code == 422, (path, st, r.status_code)
        for st in ("partial", "received", "close_requested", "closed"):
            assert (await c.get(f"{API}/reports/po-register?{q}&status={st}", headers=h)).status_code == 200, st
        assert (await c.get(f"{API}/reports/grn-register?{q}&status=posted", headers=h)).status_code == 200

        # Ageing: drafts and cancelled left out; days counted from the business date (here 45 days on).
        monkeypatch.setattr(reports_mod, "business_today", lambda: business_today() + dt.timedelta(days=45))
        rows = (await c.get(f"{API}/reports/vendor-payable-ageing?vendor_id={ven}", headers=h)).json()["data"]
        assert [(x["entry_number"], x["age_days"], x["age_bucket"]) for x in rows] == [
            (live["entry_number"], 45, "31-60 days")], rows
    _run(check, http=True)


def test_inventory_reports_value_stock_like_the_stock_page(monkeypatch):
    """Pages 124–127: stock summary per SKU at what the stock cost; lot register by received date with
    the product; ageing per SKU and batch in the business calendar; costs only with inventory.value;
    only real types and buckets."""
    import datetime as dt

    import app.services.reports as reports_mod

    async def check(c, conn, w):
        h = _token(w.b.user, w.b.company, PERMS + ["inventory.value"])
        no_value = _token(w.b.user, w.b.company, PERMS)
        product, variant, unit = (await conn.execute(text(
            "SELECT p.id, v.id, p.unit_id FROM products p JOIN product_variants v ON v.product_id = p.id "
            "WHERE p.company_id = :c AND p.unit_id IS NOT NULL LIMIT 1"), {"c": w.b.company})).one()
        # A catalogue price far from what the stock cost: the report must not use it.
        await conn.execute(text("UPDATE products SET cost_price = 999 WHERE id = :p"), {"p": product})

        async def summary_row(headers=h):
            rows = (await c.get(f"{API}/reports/stock-summary", headers=headers)).json()["data"]
            return next((x for x in rows if x["variant_id"] == str(variant)
                         and x["warehouse_name"] == wh_name), None)

        wh_name = (await conn.execute(text("SELECT name FROM warehouses WHERE id = :w"), {"w": w.b.wh})).scalar()
        before = await summary_row()
        b_qty, b_val = (Decimal(str(before["balance"])), Decimal(str(before["stock_value"]))) if before else (0, 0)

        r = await c.post(f"{API}/purchase/vendors", headers=h, json={
            "code": f"I{uuid.uuid4().hex[:6]}", "name": "QA Inv Report",
            "contacts": [{"name": "QA Contact", "phone": "9876543210", "is_primary": True}]})
        ven = r.json()["data"]["id"]
        r = await c.post(f"{API}/purchase/entries", headers=h, json={
            "vendor_id": ven, "warehouse_id": str(w.b.wh), "entry_date": TODAY,
            "invoice_number": f"B{uuid.uuid4().hex[:8]}", "invoice_date": TODAY,
            "items": [{"product_id": str(product), "variant_id": str(variant), "unit_id": str(unit),
                       "received_qty": 5, "accepted_qty": 5, "unit_price": 42}]})
        assert r.status_code == 201, r.text
        lot_id = (await conn.execute(text(
            "SELECT lot_id FROM inventory_transactions WHERE reference_id = :g AND lot_id IS NOT NULL LIMIT 1"),
            {"g": r.json()["data"]["id"]})).scalar()
        assert lot_id, "the GRN made a batch"

        # 124: per SKU, +5 at ₹42 = +₹210 (not 5 × ₹999).
        after = await summary_row()
        assert Decimal(str(after["balance"])) - b_qty == 5, after
        assert Decimal(str(after["stock_value"])) - b_val == 210, after
        assert (await summary_row(no_value))["stock_value"] is None
        assert (await c.get(f"{API}/reports/stock-summary?product_type=raw_materials", headers=h)).status_code == 422
        assert (await c.get(f"{API}/reports/stock-summary?product_type=raw_material", headers=h)).status_code == 200

        # 126: dated by when it was received, with the product; cost only with inventory.value.
        received = business_today() - dt.timedelta(days=10)
        await conn.execute(text("UPDATE inventory_lots SET received_date = :d WHERE id = :i"), {"d": received, "i": lot_id})
        q = f"from_date={received.isoformat()}&to_date={received.isoformat()}"
        rows = (await c.get(f"{API}/reports/material-lot-register?{q}", headers=h)).json()["data"]
        lot = next(x for x in rows if x["id"] == str(lot_id))
        assert lot["lot_date"] == received.isoformat() and lot["product_name"] and Decimal(str(lot["unit_cost"])) == 42
        rows = (await c.get(f"{API}/reports/material-lot-register?{q}", headers=no_value)).json()["data"]
        assert next(x for x in rows if x["id"] == str(lot_id))["unit_cost"] is None
        assert (await c.get(f"{API}/reports/material-lot-register?material_type=cloth", headers=h)).status_code == 422

        # 127: the batch, per SKU, ₹210, aged from the business date (45 days on).
        monkeypatch.setattr(reports_mod, "business_today", lambda: business_today() + dt.timedelta(days=45))
        rows = (await c.get(f"{API}/reports/stock-ageing", headers=h)).json()["data"]
        mine = [x for x in rows if x["lot_id"] == lot_id or x["lot_id"] == str(lot_id)]
        assert len(mine) == 1, mine
        assert Decimal(str(mine[0]["balance"])) == 5 and Decimal(str(mine[0]["stock_value"])) == 210, mine
        assert mine[0]["age_days"] == 45 and mine[0]["age_bucket"] == "31-60 days", mine
        sku = (await conn.execute(text("SELECT sku FROM product_variants WHERE id = :v"), {"v": variant})).scalar()
        assert mine[0]["sku"] == sku
        rows = (await c.get(f"{API}/reports/stock-ageing?bucket=0-30%20days", headers=h)).json()["data"]
        assert all(str(x["lot_id"]) != str(lot_id) for x in rows)
        rows = (await c.get(f"{API}/reports/stock-ageing?bucket=31-60%20days&warehouse_id={w.b.wh}", headers=no_value)).json()["data"]
        assert any(str(x["lot_id"]) == str(lot_id) for x in rows) and all(x["stock_value"] is None for x in rows)
        assert (await c.get(f"{API}/reports/stock-ageing?bucket=old", headers=h)).status_code == 422
    _run(check, http=True)


def test_production_reports(monkeypatch):
    """Pages 128–131: lots dated by their IST day and cancelled ones only when asked for; consumption
    is issued − returned at the issue's cost; job-work ages in the business calendar; real values only."""
    import datetime as dt

    import app.services.reports as reports_mod

    async def check(c, conn, w):
        h = _token(w.b.user, w.b.company)
        tag = uuid.uuid4().hex[:6]
        day = business_today() - dt.timedelta(days=3)
        # 20:00 UTC on the day before = 01:30 IST on `day`.
        made = dt.datetime.combine(day - dt.timedelta(days=1), dt.time(20, 0), tzinfo=dt.timezone.utc)

        async def lot(status):
            lid = uuid.uuid4()
            await conn.execute(text(
                "INSERT INTO production_lots (id, company_id, lot_number, planned_qty, actual_qty, status, created_at, updated_at) "
                "VALUES (:i, :c, :n, 40, 10, :s, :t, :t)"), {"i": lid, "c": w.b.company, "n": f"QL{tag}{status[:2]}", "s": status, "t": made})
            return lid

        live, dead = await lot("cutting"), await lot("cancelled")
        q = f"from_date={day.isoformat()}&to_date={day.isoformat()}"
        for path in ("production-efficiency", "lot-costing-register"):
            rows = (await c.get(f"{API}/reports/{path}?{q}", headers=h)).json()["data"]
            mine = [x for x in rows if x["lot_number"].startswith(f"QL{tag}")]
            assert [x["lot_number"] for x in mine] == [f"QL{tag}cu"], (path, rows)
            assert str(mine[0]["id"]) == str(live) and str(mine[0]["lot_date"]) == day.isoformat(), (path, mine)
            rows = (await c.get(f"{API}/reports/{path}?{q}&status=cancelled", headers=h)).json()["data"]
            assert [x["lot_number"] for x in rows if x["lot_number"].startswith(f"QL{tag}")] == [f"QL{tag}ca"], path
            assert (await c.get(f"{API}/reports/{path}?status=draft", headers=h)).status_code == 422, path
        assert (await c.get(f"{API}/reports/production-efficiency?from_date={TODAY}&to_date=2000-01-01", headers=h)).status_code == 422

        # 130: 5 issued at ₹118, 1 returned → 4 used, ₹472.
        product, unit = (await conn.execute(text(
            "SELECT id, unit_id FROM products WHERE company_id = :c AND unit_id IS NOT NULL LIMIT 1"), {"c": w.b.company})).one()
        mis = uuid.uuid4()
        await conn.execute(text(
            "INSERT INTO material_issues (id, company_id, issue_number, production_lot_id, warehouse_id, issue_date, status) "
            "VALUES (:i, :c, :n, :l, :w, :d, 'issued')"), {"i": mis, "c": w.b.company, "n": f"QM{tag}", "l": live, "w": w.b.wh, "d": day})
        await conn.execute(text(
            "INSERT INTO material_issue_items (material_issue_id, product_id, issued_qty, returned_qty, wastage_qty, unit_id, unit_cost, total_cost) "
            "VALUES (:m, :p, 5, 1, 0.5, :u, 118, 590)"), {"m": mis, "p": product, "u": unit})
        rows = (await c.get(f"{API}/reports/material-consumption?{q}", headers=h)).json()["data"]
        mine = [x for x in rows if x["issue_number"] == f"QM{tag}"]
        assert len(mine) == 1 and str(mine[0]["issue_id"]) == str(mis) and str(mine[0]["lot_id"]) == str(live), mine
        got = {k: Decimal(str(mine[0][k])) for k in ("issued_qty", "returned_qty", "consumed_qty", "total_cost")}
        assert got == {"issued_qty": 5, "returned_qty": 1, "consumed_qty": 4, "total_cost": 472}, mine

        # 131: a challan out 10 days ago reads 10 days in the business calendar (here 30 days on → 40).
        stage = uuid.uuid4()
        await conn.execute(text(
            "INSERT INTO production_stages (id, production_lot_id, stage_type, stage_name) VALUES (:i, :l, 'making', 'Stitching')"),
            {"i": stage, "l": live})
        await conn.execute(text(
            "INSERT INTO production_stage_challans (production_stage_id, challan_number, out_date, out_qty, status) "
            "VALUES (:s, :n, :d, 30, 'out')"), {"s": stage, "n": f"QJ{tag}", "d": business_today() - dt.timedelta(days=10)})
        monkeypatch.setattr(reports_mod, "business_today", lambda: business_today() + dt.timedelta(days=30))
        rows = (await c.get(f"{API}/reports/job-work-outstanding?stage_type=making", headers=h)).json()["data"]
        mine = [x for x in rows if x["challan_number"] == f"QJ{tag}"]
        assert len(mine) == 1 and mine[0]["age_days"] == 40 and str(mine[0]["lot_id"]) == str(live), mine
        assert not [x for x in (await c.get(f"{API}/reports/job-work-outstanding?stage_type=qc", headers=h)).json()["data"]
                    if x["challan_number"] == f"QJ{tag}"]
        assert (await c.get(f"{API}/reports/job-work-outstanding?stage_type=stitching", headers=h)).status_code == 422
    _run(check, http=True)


def test_sales_reports(monkeypatch):
    """Pages 132–136: credit notes shown so the columns add up; cancelled documents left out unless
    asked for; AR ageing has Not due and counts days in the business calendar; real statuses only;
    sales by product is live orders, before GST."""
    import datetime as dt

    import app.services.reports as reports_mod

    async def check(c, conn, w):
        h = _token(w.b.user, w.b.company)
        tag = uuid.uuid4().hex[:6]
        today = business_today()
        cust = uuid.uuid4()
        await conn.execute(text("INSERT INTO customers (id, company_id, code, legal_name) VALUES (:i, :c, :k, :n)"),
                           {"i": cust, "c": w.b.company, "k": f"R{tag}", "n": f"QA Sales {tag}"})

        async def invoice(n, status, total, paid, balance, due):
            iid = uuid.uuid4()
            await conn.execute(text(
                "INSERT INTO invoices (id, company_id, invoice_number, customer_id, invoice_date, due_date, status, "
                "subtotal, taxable_amount, total_amount, paid_amount, balance_amount) "
                "VALUES (:i, :c, :n, :cu, :d, :due, :s, :t, :t, :t, :p, :b)"),
                {"i": iid, "c": w.b.company, "n": f"QI{tag}{n}", "cu": cust, "d": today - dt.timedelta(days=50),
                 "due": due, "s": status, "t": total, "p": paid, "b": balance})
            return iid

        # Overdue 20 days: ₹1,000, ₹300 paid, ₹200 credit note → ₹500 owed. Not due yet: ₹400. Cancelled: ₹999.
        over = await invoice(1, "partial", 1000, 300, 500, today - dt.timedelta(days=20))
        await invoice(2, "unpaid", 400, 0, 400, today + dt.timedelta(days=10))
        gone = await invoice(3, "cancelled", 999, 0, 999, today - dt.timedelta(days=20))
        await conn.execute(text(
            "INSERT INTO credit_notes (company_id, credit_note_number, customer_id, invoice_id, credit_note_date, total_amount) "
            "VALUES (:c, :n, :cu, :i, :d, 200)"), {"c": w.b.company, "n": f"QC{tag}", "cu": cust, "i": over, "d": today})
        q = f"from_date={(today - dt.timedelta(days=60)).isoformat()}&to_date={today.isoformat()}"

        # 132: one row, cancelled left out, columns add up.
        rows = [x for x in (await c.get(f"{API}/reports/sales-summary?{q}", headers=h)).json()["data"]
                if x["customer_name"] == f"QA Sales {tag}"]
        assert len(rows) == 1 and rows[0]["invoice_count"] == 2, rows
        got = {k: Decimal(str(rows[0][k])) for k in ("total_amount", "paid_amount", "credited_amount", "outstanding")}
        assert got == {"total_amount": 1400, "paid_amount": 300, "credited_amount": 200, "outstanding": 900}, rows

        # 134: Not due; days overdue in the business calendar (here 5 days on → 25); cancelled only when asked.
        monkeypatch.setattr(reports_mod, "business_today", lambda: today + dt.timedelta(days=5))
        rows = {x["invoice_number"]: x for x in (await c.get(f"{API}/reports/invoice-register?{q}&customer_id={cust}", headers=h)).json()["data"]}
        assert set(rows) == {f"QI{tag}1", f"QI{tag}2"}, rows
        assert rows[f"QI{tag}1"]["age_days"] == 25 and rows[f"QI{tag}1"]["age_bucket"] == "1-30 days", rows
        assert Decimal(str(rows[f"QI{tag}1"]["credited_amount"])) == 200 and str(rows[f"QI{tag}1"]["id"]) == str(over)
        assert rows[f"QI{tag}2"]["age_bucket"] == "Not due" and rows[f"QI{tag}2"]["age_days"] == 0, rows
        rows = (await c.get(f"{API}/reports/invoice-register?{q}&customer_id={cust}&status=cancelled", headers=h)).json()["data"]
        assert [(str(x["id"]), Decimal(str(x["balance_amount"])), x["age_bucket"]) for x in rows] == [(str(gone), 0, "Cancelled")], rows

        # 133 / 136: a live order and a cancelled one; by product counts the live one, before GST.
        product, unit = (await conn.execute(text(
            "SELECT id, unit_id FROM products WHERE company_id = :c AND unit_id IS NOT NULL LIMIT 1"), {"c": w.b.company})).one()
        for n, status, qty in ((1, "confirmed", 3), (2, "cancelled", 7)):
            so = uuid.uuid4()
            await conn.execute(text(
                "INSERT INTO sales_orders (id, company_id, order_number, customer_id, order_date, status, subtotal, taxable_amount, total_amount) "
                "VALUES (:i, :c, :n, :cu, :d, :s, :t, :t, :g)"),
                {"i": so, "c": w.b.company, "n": f"QS{tag}{n}", "cu": cust, "d": today, "s": status, "t": qty * 100, "g": qty * 105})
            await conn.execute(text(
                "INSERT INTO sales_order_items (sales_order_id, product_id, quantity, unit_id, unit_price, taxable_amount, "
                "cgst_amount, sgst_amount, total_amount) VALUES (:s, :p, :q, :u, 100, :t, :g, :g, :tt)"),
                {"s": so, "p": product, "q": qty, "u": unit, "t": qty * 100, "g": qty * 2.5, "tt": qty * 105})
        rows = (await c.get(f"{API}/reports/sales-order-book?{q}&customer_id={cust}", headers=h)).json()["data"]
        assert [x["order_number"] for x in rows] == [f"QS{tag}1"] and rows[0]["id"], rows
        rows = (await c.get(f"{API}/reports/sales-order-book?{q}&customer_id={cust}&status=cancelled", headers=h)).json()["data"]
        assert [x["order_number"] for x in rows] == [f"QS{tag}2"], rows
        before = {x["product_name"]: x for x in (await c.get(f"{API}/reports/sales-by-product?{q}&product_id={product}", headers=h)).json()["data"]}
        row = next(iter(before.values()))
        # Other orders of this product in the period may exist; ours adds 3 pieces, ₹300 + ₹15 GST, never the 7 cancelled.
        await conn.execute(text("UPDATE sales_orders SET status = 'cancelled' WHERE order_number = :n"), {"n": f"QS{tag}1"})
        after = next(iter((await c.get(f"{API}/reports/sales-by-product?{q}&product_id={product}", headers=h)).json()["data"]), None)
        aq, ar, ag = (Decimal(str(after["qty_ordered"])), Decimal(str(after["revenue"])), Decimal(str(after["gst_amount"]))) if after else (0, 0, 0)
        assert Decimal(str(row["qty_ordered"])) - aq == 3, (row, after)
        assert Decimal(str(row["revenue"])) - ar == 300 and Decimal(str(row["gst_amount"])) - ag == 15, (row, after)

        # Only real statuses.
        for path, st in (("sales-order-book", "in_production"), ("sales-order-book", "partially_delivered"),
                         ("quotation-register", "accepted"), ("invoice-register", "overdue")):
            assert (await c.get(f"{API}/reports/{path}?status={st}", headers=h)).status_code == 422, (path, st)
        for path, st in (("sales-order-book", "processing"), ("sales-order-book", "partial"),
                         ("quotation-register", "converted"), ("quotation-register", "approved")):
            assert (await c.get(f"{API}/reports/{path}?status={st}", headers=h)).status_code == 200, (path, st)
    _run(check, http=True)


def test_finance_reports():
    """Pages 137–141: payment modes are the real ones; the registers carry ids to open each document;
    cancelled credit / debit notes are left out; the credit note register shows taxable and GST; the GST
    report leaves out cancelled invoices and draft / cancelled GRNs, takes credit notes off output tax
    and gives a net payable per month."""
    async def check(c, conn, w):
        h = _token(w.b.user, w.b.company)
        tag = uuid.uuid4().hex[:6]
        # An old, quiet month in company B; the GST checks compare before and after, so other rows don't matter.
        import datetime as dt
        d = dt.date(2011, int(tag[:2], 16) % 12 + 1, 15)
        day = d.isoformat()
        q = f"from_date={day[:8]}01&to_date={day[:8]}28"
        cust, ven, inv, grn = uuid.uuid4(), uuid.uuid4(), uuid.uuid4(), uuid.uuid4()
        await conn.execute(text("INSERT INTO customers (id, company_id, code, legal_name) VALUES (:i, :c, :k, :n)"),
                           {"i": cust, "c": w.b.company, "k": f"F{tag}", "n": f"QA Fin {tag}"})
        await conn.execute(text("INSERT INTO vendors (id, company_id, code, name) VALUES (:i, :c, :k, :n)"),
                           {"i": ven, "c": w.b.company, "k": f"F{tag}", "n": f"QA Fin Ven {tag}"})

        def tax_of(rows, month):
            r = next((x for x in rows if x["month"] == month), None)
            return sum(Decimal(str(r[k])) for k in ("cgst_amount", "sgst_amount", "igst_amount")) if r else Decimal(0)

        async def gst():
            r = await c.get(f"{API}/reports/gst-summary?{q}", headers=h)
            assert r.status_code == 200, r.text
            d = r.json()["data"]
            s = next((x for x in d["summary"] if x["month"] == day[:7]), None)
            return ({k: tax_of(d[k], day[:7]) for k in ("output", "credit_notes", "input")},
                    {k: Decimal(str(s[k])) if s else Decimal(0) for k in ("output_tax", "credit_note_tax", "net_output_tax", "input_tax", "net_payable")})

        before, before_sum = await gst()

        async def invoice(n, status, gst_each):
            iid = inv if n == 1 else uuid.uuid4()
            await conn.execute(text(
                "INSERT INTO invoices (id, company_id, invoice_number, customer_id, invoice_date, due_date, status, subtotal, "
                "taxable_amount, cgst_amount, sgst_amount, total_amount, paid_amount, balance_amount) "
                "VALUES (:i, :c, :n, :cu, :d, :d, :s, 1000, 1000, :g, :g, :t, 0, :t)"),
                {"i": iid, "c": w.b.company, "n": f"QF{tag}{n}", "cu": cust, "d": d, "s": status, "g": gst_each, "t": 1000 + 2 * gst_each})

        async def entry(n, status, gst_each):
            await conn.execute(text(
                "INSERT INTO purchase_entries (id, company_id, entry_number, vendor_id, warehouse_id, entry_date, status, "
                "taxable_amount, cgst_amount, sgst_amount, total_amount, balance_amount) "
                "VALUES (:i, :c, :n, :v, :w, :d, :s, 500, :g, :g, :t, :t)"),
                {"i": grn if n == 1 else uuid.uuid4(), "c": w.b.company, "n": f"QG{tag}{n}", "v": ven, "w": w.b.wh,
                 "d": d, "s": status, "g": gst_each, "t": 500 + 2 * gst_each})

        # Output ₹60 live (+ ₹500 cancelled); input ₹30 confirmed (+ ₹400 draft, ₹300 cancelled).
        await invoice(1, "unpaid", 30)
        await invoice(2, "cancelled", 250)
        await entry(1, "confirmed", 15)
        await entry(2, "draft", 200)
        await entry(3, "cancelled", 150)
        # Credit notes: ₹10 GST live, ₹70 cancelled. Debit notes: one live, one cancelled.
        cn_live, cn_gone = uuid.uuid4(), uuid.uuid4()
        for cid, n, st, g in ((cn_live, 1, "issued", 5), (cn_gone, 2, "cancelled", 35)):
            await conn.execute(text(
                "INSERT INTO credit_notes (id, company_id, credit_note_number, customer_id, invoice_id, credit_note_date, "
                "taxable_amount, cgst_amount, sgst_amount, total_amount, status) "
                "VALUES (:i, :c, :n, :cu, :inv, :d, 100, :g, :g, :t, :s)"),
                {"i": cid, "c": w.b.company, "n": f"QC{tag}{n}", "cu": cust, "inv": inv, "d": d, "g": g, "t": 100 + 2 * g, "s": st})
        dn_live = uuid.uuid4()
        for did, n, st in ((dn_live, 1, "issued"), (uuid.uuid4(), 2, "cancelled")):
            await conn.execute(text(
                "INSERT INTO debit_notes (id, company_id, debit_note_number, vendor_id, purchase_entry_id, debit_note_date, total_amount, status) "
                "VALUES (:i, :c, :n, :v, :e, :d, 25, :s)"),
                {"i": did, "c": w.b.company, "n": f"QD{tag}{n}", "v": ven, "e": grn, "d": d, "s": st})
        rec, pay = uuid.uuid4(), uuid.uuid4()
        await conn.execute(text("INSERT INTO payments (id, company_id, payment_number, customer_id, payment_date, amount, payment_mode) "
                                "VALUES (:i, :c, :n, :cu, :d, 50, 'other')"), {"i": rec, "c": w.b.company, "n": f"QR{tag}", "cu": cust, "d": d})
        await conn.execute(text("INSERT INTO vendor_payments (id, company_id, payment_number, vendor_id, payment_date, amount, payment_mode) "
                                "VALUES (:i, :c, :n, :v, :d, 40, 'upi')"), {"i": pay, "c": w.b.company, "n": f"QP{tag}", "v": ven, "d": d})

        # 141: GST report moves by exactly the live documents, and nets them per month.
        after, after_sum = await gst()
        assert {k: after[k] - before[k] for k in after} == {"output": 60, "credit_notes": 10, "input": 30}, (before, after)
        delta = {k: after_sum[k] - before_sum[k] for k in after_sum}
        assert delta == {"output_tax": 60, "credit_note_tax": 10, "net_output_tax": 50, "input_tax": 30, "net_payable": 20}, delta
        assert after_sum["net_payable"] == after_sum["output_tax"] - after_sum["credit_note_tax"] - after_sum["input_tax"]

        # 137 / 138: real modes only; ids to open each payment.
        rows = (await c.get(f"{API}/reports/receipt-register?{q}&customer_id={cust}&payment_mode=other", headers=h)).json()["data"]
        assert [str(x["id"]) for x in rows] == [str(rec)], rows
        rows = (await c.get(f"{API}/reports/payment-register?{q}&vendor_id={ven}&payment_mode=upi", headers=h)).json()["data"]
        assert [str(x["id"]) for x in rows] == [str(pay)], rows
        for path in ("receipt-register", "payment-register"):
            assert (await c.get(f"{API}/reports/{path}?payment_mode=card", headers=h)).status_code == 422, path

        # 139 / 140: cancelled notes left out; ids, taxable and GST, and the document each note is against.
        rows = (await c.get(f"{API}/reports/credit-note-register?{q}&customer_id={cust}", headers=h)).json()["data"]
        assert len(rows) == 1 and str(rows[0]["id"]) == str(cn_live) and str(rows[0]["invoice_id"]) == str(inv), rows
        assert (Decimal(str(rows[0]["taxable_amount"])), Decimal(str(rows[0]["gst_amount"]))) == (100, 10), rows
        rows = (await c.get(f"{API}/reports/debit-note-register?{q}&vendor_id={ven}", headers=h)).json()["data"]
        assert [(str(x["id"]), str(x["entry_id"])) for x in rows] == [(str(dn_live), str(grn))], rows

        # Another company sees none of it.
        r = await c.get(f"{API}/reports/credit-note-register?{q}", headers=w.A)
        assert r.status_code == 200 and f"QC{tag}" not in r.text
    _run(check, http=True)


def test_dashboard():
    """Page 146: revenue this month is before GST less credit notes; receivable and payable are every
    open invoice / GRN, any date, never below zero; open lots are cutting, checking or packing, any date;
    material lots count only with stock; orders to ship; each section only for users who may see it."""
    import datetime as dt

    async def check(c, conn, w):
        h = _token(w.b.user, w.b.company, PERMS + ["production.view", "materials.view", "sales.view"])
        tag = uuid.uuid4().hex[:6]
        today = business_today()
        old = today - dt.timedelta(days=400)
        co = w.b.company

        async def dash(headers=h):
            r = await c.get(f"{API}/reports/dashboard", headers=headers)
            assert r.status_code == 200, r.text
            return r.json()["data"]
        before = await dash()

        cust, ven = uuid.uuid4(), uuid.uuid4()
        await conn.execute(text("INSERT INTO customers (id, company_id, code, legal_name) VALUES (:i, :c, :k, :n)"),
                           {"i": cust, "c": co, "k": f"D{tag}", "n": f"QA Dash {tag}"})
        await conn.execute(text("INSERT INTO vendors (id, company_id, code, name) VALUES (:i, :c, :k, :n)"),
                           {"i": ven, "c": co, "k": f"D{tag}", "n": f"QA Dash Ven {tag}"})

        async def invoice(n, d, status, taxable, total, balance):
            await conn.execute(text(
                "INSERT INTO invoices (company_id, invoice_number, customer_id, invoice_date, due_date, status, subtotal, "
                "taxable_amount, total_amount, paid_amount, balance_amount) VALUES (:c, :n, :cu, :d, :d, :s, :t, :t, :g, 0, :b)"),
                {"c": co, "n": f"QD{tag}{n}", "cu": cust, "d": d, "s": status, "t": taxable, "g": total, "b": balance})
        # This month: ₹1,000 before GST (₹1,050 with), ₹1,050 owed. Last year: ₹300 still owed.
        # Over-credited (−₹50) and cancelled (₹999) don't count.
        await invoice(1, today, "unpaid", 1000, 1050, 1050)
        await invoice(2, old, "partial", 300, 300, 300)
        await invoice(3, old, "partial", 100, 100, -50)
        await invoice(4, today, "cancelled", 999, 999, 999)
        for n, st in ((1, "issued"), (2, "cancelled")):
            await conn.execute(text(
                "INSERT INTO credit_notes (company_id, credit_note_number, customer_id, credit_note_date, taxable_amount, total_amount, status) "
                "VALUES (:c, :n, :cu, :d, 100, 105, :s)"), {"c": co, "n": f"QC{tag}{n}", "cu": cust, "d": today, "s": st})

        async def grn(n, d, status, total, paid):
            await conn.execute(text(
                "INSERT INTO purchase_entries (company_id, entry_number, vendor_id, warehouse_id, entry_date, status, "
                "taxable_amount, total_amount, paid_amount) VALUES (:c, :n, :v, :w, :d, :s, :t, :t, :p)"),
                {"c": co, "n": f"QG{tag}{n}", "v": ven, "w": w.b.wh, "d": d, "s": status, "t": total, "p": paid})
        # Last year ₹210 owed; overpaid (−₹90) and draft (₹500) don't count.
        await grn(1, old, "confirmed", 210, 0)
        await grn(2, old, "confirmed", 210, 300)
        await grn(3, today, "draft", 500, 0)

        # A lot started months ago and now packing counts; a completed one doesn't.
        old_lot = uuid.uuid4()
        await conn.execute(text("INSERT INTO production_lots (id, company_id, lot_number, status, planned_qty, created_at) "
                                "VALUES (:i, :c, :n, 'packing', 40, now() - interval '90 days')"), {"i": old_lot, "c": co, "n": f"QL{tag}1"})
        await conn.execute(text("INSERT INTO production_lots (company_id, lot_number, status, planned_qty) VALUES (:c, :n, 'completed', 40)"),
                           {"c": co, "n": f"QL{tag}2"})
        # A yarn lot with nothing left doesn't count as in stock.
        await conn.execute(text("INSERT INTO inventory_lots (company_id, lot_number, material_type) VALUES (:c, :n, 'yarn')"),
                           {"c": co, "n": f"QY{tag}"})
        for n, st in ((1, "confirmed"), (2, "partial"), (3, "cancelled"), (4, "completed")):
            await conn.execute(text("INSERT INTO sales_orders (company_id, order_number, customer_id, order_date, status) "
                                    "VALUES (:c, :n, :cu, :d, :s)"), {"c": co, "n": f"QS{tag}{n}", "cu": cust, "d": today, "s": st})

        after = await dash()
        m0, m1 = before["money"], after["money"]
        diff = lambda k: Decimal(str(m1[k])) - Decimal(str(m0[k]))  # noqa: E731
        assert (diff("revenue_mtd"), diff("receivable"), diff("payable")) == (900, 1350, 210), (m0, m1)
        months = [x["month"] for x in m1["monthly"]]
        assert months[0] == f"{today.year}-01" and months[-1] == today.strftime("%Y-%m") and len(months) == today.month, months
        assert Decimal(str(m1["monthly"][-1]["revenue"])) == Decimal(str(m1["revenue_mtd"])), m1["monthly"][-1]
        p0, p1 = before["production"], after["production"]
        assert p1["open_lots"] - p0["open_lots"] == 1 and p1["in_qc_or_packing"] - p0["in_qc_or_packing"] == 1, (p0, p1)
        assert all(x["id"] for x in p1["recent_lots"]) and len(p1["recent_lots"]) <= 8
        assert after["materials"]["yarn_lots"] == before["materials"]["yarn_lots"], (before["materials"], after["materials"])
        assert after["orders_to_ship"] - before["orders_to_ship"] == 2, (before["orders_to_ship"], after["orders_to_ship"])

        # Only the sections a user may see; another company sees none of this.
        only_prod = await dash(_token(w.b.user, w.b.company, ["production.view"]))
        assert only_prod["money"] is None and only_prod["materials"] is None and only_prod["orders_to_ship"] is None
        assert only_prod["production"]["open_lots"] == p1["open_lots"]
        r = await c.get(f"{API}/reports/dashboard", headers=w.A)
        assert r.status_code == 200 and f"QL{tag}" not in r.text
    _run(check, http=True)
