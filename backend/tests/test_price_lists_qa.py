"""Price list QA fixes D-140..D-142: what a price list and its prices may hold.

Run: python -m pytest tests/test_price_lists_qa.py -q
"""
import uuid

from sqlalchemy import text

from tests.test_tenant_rls import API, _run


def test_price_list_rules():
    async def check(c, conn, w):
        url = f"{API}/sales/price-lists"
        tag = uuid.uuid4().hex[:6]
        for body in ({"name": "   "}, {"name": "N" * 201},
                     {"name": f"QA {tag} d", "valid_from": "2027-02-01", "valid_to": "2027-01-01"}):
            r = await c.post(url, json=body, headers=w.B)
            assert r.status_code in (400, 422), (body, r.status_code)

        r1 = await c.post(url, json={"name": f"  QA {tag} one ", "is_default": True}, headers=w.B)
        assert r1.status_code == 201, r1.text
        one = r1.json()["data"]
        assert one["name"] == f"QA {tag} one"
        r2 = await c.post(url, json={"name": f"QA {tag} two", "is_default": True}, headers=w.B)
        two = r2.json()["data"]
        lists = (await c.get(url, headers=w.B)).json()["data"]
        assert [x["id"] for x in lists if x["is_default"]] == [two["id"]], "only the newest default stays default"

        # A duplicate name (any case) is a clear 409, not a server error; so is renaming onto one.
        r = await c.post(url, json={"name": f"qa {tag} ONE"}, headers=w.B)
        assert r.status_code == 409 and "already exists" in r.text
        r = await c.patch(f"{url}/{two['id']}", json={"name": f"QA {tag} one"}, headers=w.B)
        assert r.status_code == 409
        r = await c.patch(f"{url}/{two['id']}", json={"valid_from": "2027-03-01", "valid_to": "2027-01-01"}, headers=w.B)
        assert r.status_code == 422
        r = await c.patch(f"{url}/{two['id']}", json={"valid_to": "2027-01-01"}, headers=w.B)
        assert r.status_code == 200
        r = await c.patch(f"{url}/{two['id']}", json={"valid_from": "2027-02-01"}, headers=w.B)
        assert r.status_code == 422, "the merged dates are checked too"

        # Prices.
        pv = (await conn.execute(text(
            "SELECT p.id, v.id FROM products p JOIN product_variants v ON v.product_id = p.id "
            "WHERE p.company_id = :c LIMIT 1"), {"c": w.b.company})).first()
        other_variant = (await conn.execute(text(
            "SELECT v.id FROM product_variants v JOIN products p ON p.id = v.product_id "
            "WHERE p.company_id = :c AND v.product_id <> :p LIMIT 1"), {"c": w.b.company, "p": pv[0]})).scalar()
        items = f"{url}/{one['id']}/items"
        base = {"product_id": str(pv[0]), "unit_price": 100}
        bad = [{"unit_price": -1}, {"unit_price": 0}, {"discount_pct": 150}, {"discount_pct": -5},
               {"min_quantity": -1}, {"min_quantity": 10, "max_quantity": 5},
               {"valid_from": "2027-02-01", "valid_to": "2027-01-01"}]
        if other_variant:
            bad.append({"variant_id": str(other_variant)})
        for b in bad:
            r = await c.post(items, json={**base, **b}, headers=w.B)
            assert r.status_code == 422, (b, r.status_code, r.text[:200])
        r = await c.post(items, json={**base, "variant_id": str(pv[1]), "min_quantity": 1, "max_quantity": 50, "unit_price": 120.5}, headers=w.B)
        assert r.status_code == 201, r.text
        item = r.json()["data"]["id"]
        assert (await c.patch(f"{url}/items/{item}", json={"unit_price": -3}, headers=w.B)).status_code == 422
        assert (await c.patch(f"{url}/items/{item}", json={"min_quantity": 60}, headers=w.B)).status_code == 422
        r = await c.patch(f"{url}/items/{item}", json={"max_quantity": None, "variant_id": None}, headers=w.B)
        assert r.status_code == 200 and r.json()["data"]["max_quantity"] is None and r.json()["data"]["variant_id"] is None
        r = await c.patch(f"{url}/items/{item}", json={"unit_price": None}, headers=w.B)
        assert r.status_code == 200 and float(r.json()["data"]["unit_price"]) == 120.5, "a required field can't be cleared"

        # Another company can't see or touch them.
        assert (await c.get(items, headers=w.A)).status_code == 404
        assert (await c.patch(f"{url}/items/{item}", json={"unit_price": 1}, headers=w.A)).status_code == 404
        assert all(x["id"] != one["id"] for x in (await c.get(url, headers=w.A)).json()["data"])
    _run(check, http=True)
