"""Style page QA fixes D-087, D-089: the style carries its own names and SKUs;
a style can be retired and brought back.

Run: python -m pytest tests/test_style_detail_qa.py -q
"""
from sqlalchemy import text

from app.core.security import create_access_token
from tests.test_tenant_rls import API, _run


def test_style_detail_names_and_active_toggle():
    async def check(c, conn, w):
        url = f"{API}/production/styles/{w.style}"
        size_id, size_name = (await conn.execute(text("SELECT id, name FROM sizes WHERE company_id = :c LIMIT 1"), {"c": w.b.company})).one()
        colour_id, colour_name = (await conn.execute(text("SELECT id, name FROM colours WHERE company_id = :c LIMIT 1"), {"c": w.b.company})).one()
        r = await c.post(f"{API}/purchase/vendors", json={
            "code": "QA-AGT-DT", "name": "QA Agent Detail", "vendor_type": "agent",
            "contacts": [{"name": "QA", "phone": "9000000000", "is_primary": True}]}, headers=w.B)
        assert r.status_code == 201, r.text
        agent = r.json()["data"]["id"]
        st = (await c.get(url, headers=w.B)).json()["data"]
        r = await c.patch(url, json={
            "name": st["name"], "code": st["code"], "final_output_unit": "Pieces",
            "sizes": [{"size_id": str(size_id)}], "colours": [{"colour_id": str(colour_id)}],
            "additional_costs": [{"cost_type": "agent_commission", "description": "Fee", "amount": 2, "party_vendor_id": agent}],
        }, headers=w.B)
        assert r.status_code == 200, r.text

        # A role with production.view only still gets every name (D-087).
        prod_only = {"Authorization": "Bearer " + create_access_token({
            "sub": str(w.b.user), "company_id": str(w.b.company), "email": "t", "permissions": ["production.view"]})}
        assert (await c.get(f"{API}/master/sizes", headers=prod_only)).status_code == 403
        d = (await c.get(url, headers=prod_only)).json()["data"]
        assert d["sizes"][0]["size_name"] == size_name
        assert d["colours"][0]["colour_name"] == colour_name
        assert d["additional_costs"][0]["party_vendor_name"] == "QA Agent Detail"
        assert d["skus"] and all(x["sku"] for x in d["skus"])

        # Retire and bring back (D-089).
        active = f"{url}/active"
        assert (await c.patch(active, json={"is_active": False}, headers=prod_only)).status_code == 403
        assert (await c.patch(active, json={"is_active": False}, headers=w.A)).status_code == 404
        r = await c.patch(active, json={"is_active": False}, headers=w.B)
        assert r.status_code == 200 and r.json()["data"]["is_active"] is False
        r = await c.post(f"{API}/production/lots", json={"style_id": str(w.style), "planned_qty": 5}, headers=w.B)
        assert r.status_code == 422 and r.json()["error"]["code"] == "STYLE_INACTIVE"
        r = await c.patch(active, json={"is_active": True}, headers=w.B)
        assert r.status_code == 200 and r.json()["data"]["is_active"] is True
        r = await c.post(f"{API}/production/lots", json={"style_id": str(w.style), "planned_qty": 5}, headers=w.B)
        assert r.status_code == 201, r.text
    _run(check, http=True)
