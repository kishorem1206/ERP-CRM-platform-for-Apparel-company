"""Editing and deleting purchase orders and GRNs after they are saved.

Runs over HTTP with two companies and row-level security on (tests.test_tenant_rls._run).
Run one test at a time: python -m pytest tests/test_purchase_edit_delete.py::<test> -q
"""
from datetime import date

from sqlalchemy import text

from app.core.security import create_access_token
from tests.test_tenant_rls import API, _run

TODAY = date.today().isoformat()


def _token(w, *perms):
    tok = create_access_token({"sub": str(w.b.user), "company_id": str(w.b.company), "email": "t", "permissions": list(perms)})
    return {"Authorization": f"Bearer {tok}"}


def _line(w, qty, rate=100, **extra):
    return {"product_id": str(w.b.yarn), "unit_id": str(w.b.kg), "ordered_qty": qty, "unit_price": rate, "gst_rate": 5, **extra}


async def _po(c, w, *lines):
    r = await c.post(f"{API}/purchase/orders", headers=w.B, json={
        "vendor_id": str(w.b.vendor), "warehouse_id": str(w.b.wh), "order_date": TODAY, "items": list(lines)})
    assert r.status_code == 201, r.text
    return r.json()["data"]


async def _grn(c, w, po, qty):
    line = po["items"][0]
    r = await c.post(f"{API}/purchase/entries", headers=w.B, json={
        "purchase_order_id": po["id"], "vendor_id": str(w.b.vendor), "warehouse_id": str(w.b.wh), "entry_date": TODAY,
        "items": [{"po_item_id": line["id"], "product_id": str(w.b.yarn), "unit_id": str(w.b.kg),
                   "received_qty": qty, "accepted_qty": qty, "unit_price": 100}]})
    assert r.status_code == 201, r.text
    return r.json()["data"]


async def _stock(conn, w):
    return float((await conn.execute(text(
        "SELECT COALESCE(SUM(quantity * direction), 0) FROM inventory_transactions WHERE product_id = :p AND warehouse_id = :w"
    ), {"p": w.b.yarn, "w": w.b.wh})).scalar())


def _edit_body(w, po, items):
    return {"vendor_id": str(w.b.vendor), "warehouse_id": str(w.b.wh), "order_date": TODAY,
            "expected_date": TODAY, "notes": "edited", "items": items}


def test_po_edit_changes_lines_and_totals():
    async def check(c, conn, w):
        po = await _po(c, w, _line(w, 10), _line(w, 3, 50))
        first, second = po["items"]
        r = await c.put(f"{API}/purchase/orders/{po['id']}", headers=w.B, json=_edit_body(w, po, [
            {**_line(w, 20), "id": first["id"]},      # changed
            _line(w, 2, 10),                           # new; the second line is dropped
        ]))
        assert r.status_code == 200, r.text
        out = r.json()["data"]
        assert out["notes"] == "edited" and len(out["items"]) == 2
        assert {float(i["ordered_qty"]) for i in out["items"]} == {20.0, 2.0}
        assert second["id"] not in {i["id"] for i in out["items"]}
        assert float(out["taxable_amount"]) == 2020.0 and float(out["total_amount"]) == 2121.0  # +5% GST, CGST/SGST
        assert float(out["cgst_amount"]) == 50.5 and float(out["igst_amount"]) == 0
        # A line id from somewhere else is refused.
        r = await c.put(f"{API}/purchase/orders/{po['id']}", headers=w.B,
                        json=_edit_body(w, po, [{**_line(w, 1), "id": str(w.po_item)}]))
        assert r.status_code == 422 and "isn't on this PO" in r.text
        # Another company can't see it to edit or delete it.
        assert (await c.put(f"{API}/purchase/orders/{po['id']}", headers=w.A, json=_edit_body(w, po, [_line(w, 1)]))).status_code in (403, 404)
        assert (await c.delete(f"{API}/purchase/orders/{po['id']}", headers=w.A)).status_code == 404
        audit = (await conn.execute(text(
            "SELECT count(*) FROM audit_logs WHERE entity_type = 'purchase_order' AND entity_id = :i AND action = 'update'"
        ), {"i": po["id"]})).scalar()
        assert audit == 1
    _run(check, http=True)


def test_editing_an_approved_po_needs_approval_again_unless_you_can_approve():
    async def check(c, conn, w):
        po = await _po(c, w, _line(w, 10))
        assert (await c.post(f"{API}/purchase/orders/{po['id']}/approve", headers=w.B)).status_code == 200
        body = _edit_body(w, po, [{**_line(w, 12), "id": po["items"][0]["id"]}])
        r = await c.put(f"{API}/purchase/orders/{po['id']}", headers=w.B, json=body)     # an approver: stays approved
        assert r.status_code == 200 and r.json()["data"]["status"] == "approved"
        editor = _token(w, "purchase.view", "purchase.edit")
        r = await c.put(f"{API}/purchase/orders/{po['id']}", headers=editor, json={**body, "notes": "again"})
        assert r.status_code == 200 and r.json()["data"]["status"] == "draft", r.text
        assert r.json()["data"]["approved_by"] is None
    _run(check, http=True)


def test_po_with_goods_received_cannot_be_edited_or_deleted():
    async def check(c, conn, w):
        po = await _po(c, w, _line(w, 10))
        await c.post(f"{API}/purchase/orders/{po['id']}/approve", headers=w.B)
        await _grn(c, w, po, 4)
        r = await c.put(f"{API}/purchase/orders/{po['id']}", headers=w.B,
                        json=_edit_body(w, po, [{**_line(w, 1), "id": po["items"][0]["id"]}]))
        assert r.status_code == 422 and "can't be edited" in r.text
        r = await c.delete(f"{API}/purchase/orders/{po['id']}", headers=w.B)
        assert r.status_code == 422 and "can't be deleted" in r.text
    _run(check, http=True)


def test_po_delete_hides_it_and_needs_the_permission():
    async def check(c, conn, w):
        po = await _po(c, w, _line(w, 10))
        no_delete = _token(w, "purchase.view", "purchase.edit", "purchase.create")
        assert (await c.delete(f"{API}/purchase/orders/{po['id']}", headers=no_delete)).status_code == 403
        r = await c.delete(f"{API}/purchase/orders/{po['id']}", headers=w.B)
        assert r.status_code == 200, r.text
        assert (await c.get(f"{API}/purchase/orders/{po['id']}", headers=w.B)).status_code == 404
        listed = (await c.get(f"{API}/purchase/orders?page_size=200", headers=w.B)).json()["data"]
        assert po["id"] not in {p["id"] for p in listed}
        # Kept for the record, and its number is not given out again.
        assert (await conn.execute(text("SELECT deleted_at IS NOT NULL FROM purchase_orders WHERE id = :i"), {"i": po["id"]})).scalar()
        assert (await _po(c, w, _line(w, 1)))["po_number"] != po["po_number"]
        assert (await conn.execute(text(
            "SELECT count(*) FROM audit_logs WHERE entity_id = :i AND action = 'delete'"), {"i": po["id"]})).scalar() == 1
    _run(check, http=True)


def test_grn_delete_takes_the_stock_back_and_reopens_the_po():
    async def check(c, conn, w):
        po = await _po(c, w, _line(w, 10))
        await c.post(f"{API}/purchase/orders/{po['id']}/approve", headers=w.B)
        before = await _stock(conn, w)
        first = await _grn(c, w, po, 4)
        second = await _grn(c, w, po, 6)
        assert await _stock(conn, w) == before + 10
        assert (await c.get(f"{API}/purchase/orders/{po['id']}", headers=w.B)).json()["data"]["status"] == "received"
        lot = first["items"][0]["lot_id"]

        assert (await c.delete(f"{API}/purchase/entries/{first['id']}", headers=w.A)).status_code == 404
        r = await c.delete(f"{API}/purchase/entries/{first['id']}", headers=w.B)
        assert r.status_code == 200, r.text
        assert await _stock(conn, w) == before + 6
        assert (await conn.execute(text("SELECT count(*) FROM inventory_lots WHERE id = :l"), {"l": lot})).scalar() == 0
        assert (await c.get(f"{API}/purchase/entries/{first['id']}", headers=w.B)).status_code == 404
        po_now = (await c.get(f"{API}/purchase/orders/{po['id']}", headers=w.B)).json()["data"]
        assert float(po_now["items"][0]["received_qty"]) == 6 and po_now["status"] == "partial"

        # The deleted GRN's number isn't reused.
        third = await _grn(c, w, po, 1)
        assert third["entry_number"] not in (first["entry_number"], second["entry_number"])

        # With every GRN gone the PO is open again, and can then be edited.
        for e in (second, third):
            assert (await c.delete(f"{API}/purchase/entries/{e['id']}", headers=w.B)).status_code == 200
        po_now = (await c.get(f"{API}/purchase/orders/{po['id']}", headers=w.B)).json()["data"]
        assert po_now["status"] == "approved" and float(po_now["items"][0]["received_qty"]) == 0
        assert await _stock(conn, w) == before
    _run(check, http=True)


def test_grn_whose_stock_was_used_cannot_be_deleted():
    async def check(c, conn, w):
        po = await _po(c, w, _line(w, 10))
        await c.post(f"{API}/purchase/orders/{po['id']}/approve", headers=w.B)
        grn = await _grn(c, w, po, 5)
        # Some of its batch goes out.
        await conn.execute(text("""
            INSERT INTO inventory_transactions (id, company_id, transaction_type, material_type, product_id, warehouse_id,
                lot_id, quantity, unit_id, unit_cost, total_cost, direction, transaction_date, created_by)
            SELECT gen_random_uuid(), company_id, 'stock_out', material_type, product_id, warehouse_id,
                lot_id, 2, unit_id, unit_cost, 2 * unit_cost, -1, transaction_date, created_by
            FROM inventory_transactions WHERE lot_id = :l
        """), {"l": grn["items"][0]["lot_id"]})
        r = await c.delete(f"{API}/purchase/entries/{grn['id']}", headers=w.B)
        assert r.status_code == 422 and "already been issued" in r.text
        assert (await c.get(f"{API}/purchase/entries/{grn['id']}", headers=w.B)).status_code == 200
        po_now = (await c.get(f"{API}/purchase/orders/{po['id']}", headers=w.B)).json()["data"]
        assert float(po_now["items"][0]["received_qty"]) == 5
        no_delete = _token(w, "purchase.view", "purchase.grn_edit")
        assert (await c.delete(f"{API}/purchase/entries/{grn['id']}", headers=no_delete)).status_code == 403
    _run(check, http=True)
