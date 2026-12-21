"""Delivery challan QA fixes D-158..D-160: a challan can only take out what its order still needs.

Run: python -m pytest tests/test_deliveries_qa.py -q
"""
import uuid

from sqlalchemy import text

from app.core.security import create_access_token
from app.utils.dates import business_today
from tests.test_tenant_rls import API, _run

TODAY = business_today().isoformat()
PERMS = ["sales.view", "sales.create", "sales.edit", "inventory.view", "inventory.receive"]


def _token(user, company):
    tok = create_access_token({"sub": str(user), "company_id": str(company), "email": "t", "permissions": PERMS})
    return {"Authorization": f"Bearer {tok}"}


def test_delivery_takes_only_what_the_order_needs():
    async def check(c, conn, w):
        h = _token(w.b.user, w.b.company)
        tag = uuid.uuid4().hex[:6]
        # A variant SKU with 10 in stock, and the same product's other variant with 10 too.
        pv = (await conn.execute(text(
            "SELECT p.id, v.id, p.unit_id FROM products p JOIN product_variants v ON v.product_id = p.id "
            "WHERE p.company_id = :c AND p.unit_id IS NOT NULL AND p.id = (SELECT p2.id FROM products p2 JOIN product_variants v2 "
            "ON v2.product_id = p2.id WHERE p2.company_id = :c AND p2.unit_id IS NOT NULL GROUP BY p2.id HAVING count(*) > 1 LIMIT 1) "
            "ORDER BY v.id LIMIT 2"), {"c": w.b.company})).all()
        product, variant, unit = pv[0]
        for _, v, _u in pv:
            r = await c.post(f"{API}/inventory/stock-in", headers=h, json={
                "product_id": str(product), "variant_id": str(v), "warehouse_id": str(w.b.wh), "unit_id": str(unit),
                "quantity": 10, "transaction_date": TODAY, "material_type": "finished_good"})
            assert r.status_code == 201, r.text

        async def stock(v):
            return float((await conn.execute(text(
                "SELECT COALESCE(SUM(quantity * direction), 0) FROM inventory_transactions "
                "WHERE product_id = :p AND variant_id = :v AND warehouse_id = :w"),
                {"p": product, "v": v, "w": w.b.wh})).scalar())

        cust = (await c.post(f"{API}/sales/customers", headers=h, json={"code": f"D{tag}", "legal_name": f"QA DC {tag}"})).json()["data"]["id"]

        async def order(q=4):
            r = await c.post(f"{API}/sales/orders", headers=h, json={"customer_id": cust, "order_date": TODAY, "customer_po_number": f"PO-{uuid.uuid4().hex[:8]}", "items": [
                {"product_id": str(product), "variant_id": str(variant), "unit_id": str(unit), "quantity": q, "unit_price": 100}]})
            assert r.status_code == 201, r.text
            return r.json()["data"]
        so1, so2 = await order(4), await order(2)
        line = so1["items"][0]["id"]

        def dc(so=so1, **item):
            it = {"so_item_id": line, "product_id": str(product), "quantity": 1, **item}
            return c.post(f"{API}/sales/deliveries", headers=h, json={
                "sales_order_id": so["id"], "warehouse_id": str(w.b.wh), "delivery_date": TODAY, "items": [it]})

        # Refused, and no stock moves.
        before = await stock(variant)
        for item in ({"quantity": 0}, {"quantity": -1}, {"quantity": 5}, {"so_item_id": so2["items"][0]["id"]}):
            r = await dc(**item)
            assert r.status_code == 422, (item, r.status_code, r.text[:200])
        r = await c.post(f"{API}/sales/deliveries", headers=h, json={
            "sales_order_id": so1["id"], "warehouse_id": str(w.b.wh), "delivery_date": TODAY,
            "items": [{"so_item_id": line, "product_id": str(product), "quantity": 3}, {"so_item_id": line, "product_id": str(product), "quantity": 2}]})
        assert r.status_code == 422, "two lines for the same order line can't add up past what is pending"
        r = await c.post(f"{API}/sales/deliveries", headers=h, json={
            "sales_order_id": so1["id"], "warehouse_id": str(w.b.wh), "delivery_date": TODAY,
            "vehicle_number": "V" * 40, "items": [{"so_item_id": line, "product_id": str(product), "quantity": 1}]})
        assert r.status_code == 422
        r = await c.post(f"{API}/sales/deliveries", headers=h, json={
            "sales_order_id": str(uuid.uuid4()), "warehouse_id": str(w.b.wh), "delivery_date": TODAY,
            "items": [{"so_item_id": line, "product_id": str(product), "quantity": 1}]})
        assert r.status_code == 404
        assert await stock(variant) == before

        # A good one: the order line's SKU leaves (not another variant), the order goes partial.
        other = pv[1][1]
        other_before = await stock(other)
        r = await dc(quantity=1)
        assert r.status_code == 201, r.text
        d = r.json()["data"]
        assert d["items"][0]["variant_id"] == str(variant) and d["sales_order_number"] == so1["order_number"]
        assert float(d["items"][0]["unit_price"]) == 100, "the order line's price is used"
        assert await stock(variant) == before - 1 and await stock(other) == other_before
        o = (await c.get(f"{API}/sales/orders/{so1['id']}", headers=h)).json()["data"]
        assert o["status"] == "partial" and float(o["items"][0]["delivered_qty"]) == 1

        # The rest can follow; then nothing more; a cancelled order takes nothing.
        assert (await dc(quantity=3)).status_code == 201
        o = (await c.get(f"{API}/sales/orders/{so1['id']}", headers=h)).json()["data"]
        assert o["status"] == "completed"
        assert (await dc(quantity=1)).status_code == 422
        await c.post(f"{API}/sales/orders/{so2['id']}/cancel", headers=h)
        r = await c.post(f"{API}/sales/deliveries", headers=h, json={
            "sales_order_id": so2["id"], "warehouse_id": str(w.b.wh), "delivery_date": TODAY,
            "items": [{"so_item_id": so2["items"][0]["id"], "product_id": str(product), "quantity": 1}]})
        assert r.status_code == 422 and "cancelled" in r.text

        for qs in ("page=0", "page_size=0", "page_size=5000"):
            assert (await c.get(f"{API}/sales/deliveries?{qs}", headers=h)).status_code == 422, qs

        # Another company can't see it or deliver against this order.
        assert (await c.get(f"{API}/sales/deliveries/{d['id']}", headers=w.A)).status_code == 404
        r = await c.post(f"{API}/sales/deliveries", headers=w.A, json={
            "sales_order_id": so1["id"], "warehouse_id": str(w.b.wh), "delivery_date": TODAY,
            "items": [{"so_item_id": line, "product_id": str(product), "quantity": 1}]})
        assert r.status_code == 404
    _run(check, http=True)
