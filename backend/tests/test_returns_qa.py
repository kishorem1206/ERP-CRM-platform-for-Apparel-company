"""Sales return QA fixes D-175..D-177: a return takes back exactly what its challan sent, to the same SKU.

Run: python -m pytest tests/test_returns_qa.py -q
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


def test_return_takes_back_only_what_the_challan_sent():
    async def check(c, conn, w):
        h = _token(w.b.user, w.b.company)
        tag = uuid.uuid4().hex[:6]
        product, variant, unit = (await conn.execute(text(
            "SELECT p.id, v.id, p.unit_id FROM products p JOIN product_variants v ON v.product_id = p.id "
            "WHERE p.company_id = :c AND p.unit_id IS NOT NULL LIMIT 1"), {"c": w.b.company})).one()
        r = await c.post(f"{API}/inventory/stock-in", headers=h, json={
            "product_id": str(product), "variant_id": str(variant), "warehouse_id": str(w.b.wh), "unit_id": str(unit),
            "quantity": 10, "transaction_date": TODAY, "material_type": "finished_good"})
        assert r.status_code == 201, r.text

        async def stock(v):
            return float((await conn.execute(text(
                "SELECT COALESCE(SUM(quantity * direction), 0) FROM inventory_transactions "
                "WHERE product_id = :p AND variant_id IS NOT DISTINCT FROM :v AND warehouse_id = :w"),
                {"p": product, "v": v, "w": w.b.wh})).scalar())

        async def customer(code):
            r = await c.post(f"{API}/sales/customers", headers=h, json={"code": f"{code}{tag}", "legal_name": f"QA SR {code} {tag}"})
            assert r.status_code == 201, r.text
            return r.json()["data"]["id"]
        cust, other = await customer("R"), await customer("O")
        r = await c.post(f"{API}/sales/orders", headers=h, json={"customer_id": cust, "order_date": TODAY, "customer_po_number": f"PO-{uuid.uuid4().hex[:8]}", "items": [
            {"product_id": str(product), "variant_id": str(variant), "unit_id": str(unit), "quantity": 8, "unit_price": 100}]})
        assert r.status_code == 201, r.text
        so = r.json()["data"]

        async def challan(q, returnable=True):
            r = await c.post(f"{API}/sales/deliveries", headers=h, json={
                "sales_order_id": so["id"], "warehouse_id": str(w.b.wh), "delivery_date": TODAY,
                "items": [{"so_item_id": so["items"][0]["id"], "product_id": str(product), "quantity": q, "returnable": returnable}]})
            assert r.status_code == 201, r.text
            return r.json()["data"]
        dc, dc_other, dc_fixed = await challan(3), await challan(1), await challan(1, returnable=False)
        line = dc["items"][0]["id"]

        def ret(delivery=dc, **item):
            it = {"delivery_item_id": line, "quantity": 1, "disposition": "usable_stock", **item}
            return c.post(f"{API}/sales/returns", headers=h, json={
                "delivery_id": delivery["id"], "return_date": TODAY, "items": [it]})

        # Refused, and nothing comes back into stock.
        before, plain = await stock(variant), await stock(None)
        for item in ({"quantity": 0}, {"quantity": -1}, {"quantity": 4}, {"delivery_item_id": dc_other["items"][0]["id"]},
                     {"product_id": str(uuid.uuid4())}):
            r = await ret(**item)
            assert r.status_code == 422, (item, r.status_code, r.text[:200])
        r = await ret(delivery=dc_fixed, delivery_item_id=dc_fixed["items"][0]["id"])
        assert r.status_code == 422 and "non-returnable" in r.text
        r = await c.post(f"{API}/sales/returns", headers=h, json={
            "delivery_id": dc["id"], "customer_id": other, "return_date": TODAY,
            "items": [{"delivery_item_id": line, "quantity": 1, "disposition": "usable_stock"}]})
        assert r.status_code == 422 and "customer" in r.text
        r = await c.post(f"{API}/sales/returns", headers=h, json={
            "delivery_id": dc["id"], "return_date": "2000-01-01",
            "items": [{"delivery_item_id": line, "quantity": 1, "disposition": "usable_stock"}]})
        assert r.status_code == 422
        r = await c.post(f"{API}/sales/returns", headers=h, json={"delivery_id": dc["id"], "return_date": TODAY, "items": []})
        assert r.status_code == 422
        r = await c.post(f"{API}/sales/returns", headers=h, json={
            "delivery_id": dc["id"], "return_date": TODAY, "items": [
                {"delivery_item_id": line, "quantity": 2, "disposition": "usable_stock"},
                {"delivery_item_id": line, "quantity": 2, "disposition": "scrap"}]})
        assert r.status_code == 422, "two lines can't add up past what was delivered"
        assert (await ret(delivery={"id": str(uuid.uuid4())})).status_code == 404
        assert await stock(variant) == before and await stock(None) == plain

        # A good one, sent without the variant (as the old form did): the SKU comes back, not the plain product.
        r = await ret(quantity=2)
        assert r.status_code == 201, r.text
        sr = r.json()["data"]
        assert sr["items"][0]["variant_id"] == str(variant) and sr["customer_id"] == cust
        assert sr["delivery_number"] == dc["delivery_number"]
        assert await stock(variant) == before + 2 and await stock(None) == plain
        # Scrap records the piece without stock; then nothing is left.
        assert (await ret(disposition="scrap")).status_code == 201
        assert await stock(variant) == before + 2
        r = await ret()
        assert r.status_code == 422 and "left to return" in r.text

        for qs in ("page=0", "page_size=0", "page_size=5000"):
            assert (await c.get(f"{API}/sales/returns?{qs}", headers=h)).status_code == 422, qs

        # Another company can't read it or return against this company's challan.
        assert (await c.get(f"{API}/sales/returns/{sr['id']}", headers=w.A)).status_code == 404
        r = await c.post(f"{API}/sales/returns", headers=w.A, json={
            "delivery_id": dc_other["id"], "return_date": TODAY,
            "items": [{"delivery_item_id": dc_other["items"][0]["id"], "quantity": 1, "disposition": "scrap"}]})
        assert r.status_code == 404
    _run(check, http=True)
