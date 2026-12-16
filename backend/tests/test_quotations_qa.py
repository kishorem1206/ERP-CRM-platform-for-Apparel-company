"""Quotation QA fixes D-146..D-150: what a quotation may hold, and its send/approve/reject/convert flow.

Run: python -m pytest tests/test_quotations_qa.py -q
"""
import uuid

from sqlalchemy import text

from tests.test_tenant_rls import API, _run


def test_quotation_rules_and_flow():
    async def check(c, conn, w):
        tag = uuid.uuid4().hex[:6]
        r = await c.post(f"{API}/sales/customers", json={"code": f"Q{tag}", "legal_name": f"QA Quote Buyer {tag}"}, headers=w.B)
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
        url = f"{API}/sales/quotations"

        def body(line=None, **head):
            ln = {"product_id": str(pv[0]), "unit_id": str(unit), "quantity": 3, "unit_price": 100, "gst_rate": 5, **(line or {})}
            return {"customer_id": cust, "quotation_date": "2026-12-16", "items": [ln], **head}

        # Bad values are refused, not saved (and never a server error).
        bad_lines = [{"quantity": 0}, {"quantity": -2}, {"unit_price": -5}, {"discount_pct": 150},
                     {"discount_pct": -1}, {"gst_rate": 150}, {"gst_rate": -5}, {"hsn_code": "9" * 30}]
        if other_variant:
            bad_lines.append({"variant_id": str(other_variant)})
        for ln in bad_lines:
            r = await c.post(url, json=body(ln), headers=w.B)
            assert r.status_code == 422, (ln, r.status_code, r.text[:200])
        r = await c.post(url, json={**body(), "items": []}, headers=w.B)
        assert r.status_code == 422
        r = await c.post(url, json=body(valid_until="2026-12-01"), headers=w.B)
        assert r.status_code == 422

        # Paging limits.
        for qs in ("page=0", "page_size=0", "page_size=5000"):
            assert (await c.get(f"{url}?{qs}", headers=w.B)).status_code == 422, qs

        # A good one, intrastate and interstate.
        r = await c.post(url, json=body({"variant_id": str(pv[1])}), headers=w.B)
        assert r.status_code == 201, r.text
        q1 = r.json()["data"]
        assert float(q1["total_amount"]) == 315 and float(q1["cgst_amount"]) == 7.5
        q2 = (await c.post(url, json=body(intrastate=False), headers=w.B)).json()["data"]
        assert float(q2["igst_amount"]) == 15

        # Edit: dates checked; state errors say why with 409; unknown is 404.
        assert (await c.patch(f"{url}/{q1['id']}", json={"valid_until": "2026-11-01"}, headers=w.B)).status_code == 422
        assert (await c.post(f"{url}/{q1['id']}/send", headers=w.B)).json()["data"]["status"] == "sent"
        r = await c.post(f"{url}/{q1['id']}/send", headers=w.B)
        assert r.status_code == 409 and "sent" in r.text
        assert (await c.post(f"{url}/{uuid.uuid4()}/send", headers=w.B)).status_code == 404
        r = await c.post(f"{url}/{q1['id']}/reject", headers=w.B)
        assert r.status_code == 200 and r.json()["data"]["status"] == "rejected"
        assert (await c.post(f"{url}/{q1['id']}/convert", json={"order_date": "2026-12-16"}, headers=w.B)).status_code == 409

        # Convert: works, keeps the tax type and lines, links back, and only once.
        assert (await c.post(f"{url}/{q2['id']}/approve", headers=w.B)).status_code == 200
        r = await c.post(f"{url}/{q2['id']}/convert", json={"order_date": "2026-12-10"}, headers=w.B)
        assert r.status_code == 422, "an order can't be dated before its quotation"
        r = await c.post(f"{url}/{q2['id']}/convert", json={"order_date": "2026-12-17", "expected_delivery": "2026-12-01"}, headers=w.B)
        assert r.status_code == 422
        r = await c.post(f"{url}/{q2['id']}/convert", json={"order_date": "2026-12-17"}, headers=w.B)
        assert r.status_code == 200, r.text
        so = r.json()["data"]
        assert so["quotation_id"] == q2["id"]
        assert float(so["igst_amount"]) == 15 and float(so["total_amount"]) == float(q2["total_amount"])
        assert len(so["items"]) == 1 and so["items"][0]["sku"]
        q2b = (await c.get(f"{url}/{q2['id']}", headers=w.B)).json()["data"]
        assert q2b["status"] == "converted" and q2b["converted_order_id"] == so["id"]
        assert (await c.post(f"{url}/{q2['id']}/convert", json={"order_date": "2026-12-17"}, headers=w.B)).status_code == 409
        assert (await c.patch(f"{url}/{q2['id']}", json={"notes": "x"}, headers=w.B)).status_code == 409

        # Another company can't see or act on them.
        assert (await c.get(f"{url}/{q1['id']}", headers=w.A)).status_code == 404
        for act in ("send", "approve", "reject"):
            assert (await c.post(f"{url}/{q2['id']}/{act}", headers=w.A)).status_code == 404
        assert (await c.post(f"{url}/{q2['id']}/convert", json={"order_date": "2026-12-17"}, headers=w.A)).status_code == 404
        assert all(x["id"] != q1["id"] for x in (await c.get(url, headers=w.A)).json()["data"])
        r = await c.post(url, json=body(), headers=w.A)
        assert r.status_code == 404, "company A can't quote company B's customer"
    _run(check, http=True)
