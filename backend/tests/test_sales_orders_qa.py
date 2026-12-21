"""Sales order QA fixes D-153..D-156: what an order may hold, editing, cancelling, paging.

Run: python -m pytest tests/test_sales_orders_qa.py -q
"""
import uuid

from sqlalchemy import text

from tests.test_tenant_rls import API, _run


def test_sales_order_rules_edit_cancel():
    async def check(c, conn, w):
        tag = uuid.uuid4().hex[:6]
        r = await c.post(f"{API}/sales/customers", json={"code": f"S{tag}", "legal_name": f"QA SO Buyer {tag}"}, headers=w.B)
        assert r.status_code == 201, r.text
        cust = r.json()["data"]["id"]
        pv = (await conn.execute(text(
            "SELECT p.id, v.id FROM products p JOIN product_variants v ON v.product_id = p.id "
            "WHERE p.company_id = :c LIMIT 1"), {"c": w.b.company})).first()
        other_variant = (await conn.execute(text(
            "SELECT v.id FROM product_variants v JOIN products p ON p.id = v.product_id "
            "WHERE p.company_id = :c AND v.product_id <> :p LIMIT 1"), {"c": w.b.company, "p": pv[0]})).scalar()
        unit = (await conn.execute(text(
            "SELECT id FROM units WHERE company_id = :c OR company_id IS NULL LIMIT 1"), {"c": w.b.company})).scalar()
        url = f"{API}/sales/orders"

        def body(line=None, **head):
            ln = {"product_id": str(pv[0]), "unit_id": str(unit), "quantity": 3, "unit_price": 100, "gst_rate": 5, **(line or {})}
            return {"customer_id": cust, "order_date": "2026-12-16", "customer_po_number": f"PO-{uuid.uuid4().hex[:8]}",
                    "items": [ln], **head}

        bad_lines = [{"quantity": 0}, {"quantity": -2}, {"unit_price": -5}, {"discount_pct": 150},
                     {"discount_pct": -1}, {"gst_rate": 150}, {"gst_rate": -5}, {"hsn_code": "9" * 30}]
        if other_variant:
            bad_lines.append({"variant_id": str(other_variant)})
        for ln in bad_lines:
            r = await c.post(url, json=body(ln), headers=w.B)
            assert r.status_code == 422, (ln, r.status_code, r.text[:200])
        for head in ({"expected_delivery": "2026-12-01"}, {"customer_po_quantity": -5}, {"po_tolerance_pct": -1},
                     {"po_tolerance_pct": 500}, {"customer_po_number": "P" * 150}, {"items": []}):
            r = await c.post(url, json=body(**head), headers=w.B)
            assert r.status_code == 422, (head, r.status_code, r.text[:200])
        r = await c.post(url, json=body(customer_po_quantity=100, po_tolerance_pct=5), headers=w.B)
        assert r.status_code == 422 and "tolerance" in r.text.lower()

        for qs in ("page=0", "page_size=0", "page_size=5000"):
            assert (await c.get(f"{url}?{qs}", headers=w.B)).status_code == 422, qs
        assert (await c.get(f"{url}/stock-check?product_id={pv[0]}&quantity=-3", headers=w.B)).status_code == 422

        r = await c.post(url, json=body({"variant_id": str(pv[1])}, customer_po_number=f"PO-{tag}", customer_po_quantity=3), headers=w.B)
        assert r.status_code == 201, r.text
        o1 = r.json()["data"]
        assert float(o1["total_amount"]) == 315 and o1["items"][0]["sku"]

        # Edit: expected delivery, notes, PO number; dates checked.
        r = await c.patch(f"{url}/{o1['id']}", json={"expected_delivery": "2027-01-10", "notes": "n", "customer_po_number": "PO-X"}, headers=w.B)
        assert r.status_code == 200 and r.json()["data"]["expected_delivery"] == "2027-01-10" and r.json()["data"]["customer_po_number"] == "PO-X"
        assert (await c.patch(f"{url}/{o1['id']}", json={"expected_delivery": "2026-11-01"}, headers=w.B)).status_code == 422

        # Cancel: once, with a reason the second time; then no edits; unknown is 404.
        r = await c.post(f"{url}/{o1['id']}/cancel", headers=w.B)
        assert r.status_code == 200 and r.json()["data"]["status"] == "cancelled"
        r = await c.post(f"{url}/{o1['id']}/cancel", headers=w.B)
        assert r.status_code == 409 and "cancelled" in r.text
        assert (await c.patch(f"{url}/{o1['id']}", json={"notes": "x"}, headers=w.B)).status_code == 409
        assert (await c.post(f"{url}/{uuid.uuid4()}/cancel", headers=w.B)).status_code == 404

        # Another company can't see or act on it.
        assert (await c.get(f"{url}/{o1['id']}", headers=w.A)).status_code == 404
        assert (await c.post(f"{url}/{o1['id']}/cancel", headers=w.A)).status_code == 404
        assert (await c.patch(f"{url}/{o1['id']}", json={"notes": "x"}, headers=w.A)).status_code == 404
        assert all(x["id"] != o1["id"] for x in (await c.get(url, headers=w.A)).json()["data"])
    _run(check, http=True)
