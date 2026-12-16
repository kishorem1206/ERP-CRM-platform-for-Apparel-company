"""Size chart QA fixes D-092, D-093, D-099: what a chart may be saved with,
unique names, and size names sent with the chart.

Run: python -m pytest tests/test_size_charts_qa.py -q
"""
import uuid

from sqlalchemy import text

from tests.test_tenant_rls import API, _run


def test_size_chart_rules():
    async def check(c, conn, w):
        url = f"{API}/production/size-charts"
        tag = uuid.uuid4().hex[:6]
        (s1, n1), (s2, _) = (await conn.execute(text(
            "SELECT id, name FROM sizes WHERE company_id = :c ORDER BY name LIMIT 2"), {"c": w.b.company})).all()

        for body in ({"name": "   "}, {"name": "N" * 101}, {"name": f"Neg {tag}", "items": [{"size_id": str(s1), "quantity": -1}]}):
            r = await c.post(url, json=body, headers=w.B)
            assert r.status_code == 422, (body, r.status_code)

        r = await c.post(url, json={"name": f"  Chart {tag} ", "items": [
            {"size_id": str(s1), "quantity": 5}, {"size_id": str(s1), "quantity": 6, "sort_order": 1}, {"size_id": str(s2), "sort_order": 2}]}, headers=w.B)
        assert r.status_code == 201, r.text
        chart = r.json()["data"]
        assert chart["name"] == f"Chart {tag}"
        # The repeated size is kept once (the first, with 5).
        assert len(chart["items"]) == 2
        assert chart["items"][0]["size_name"] == n1 and float(chart["items"][0]["quantity"]) == 5

        # Names are unique whatever the case, on create and on rename.
        r = await c.post(url, json={"name": f"CHART {tag}"}, headers=w.B)
        assert r.status_code == 422 and r.json()["error"]["code"] == "DUPLICATE_SIZE_CHART"
        other = (await c.post(url, json={"name": f"Other {tag}"}, headers=w.B)).json()["data"]
        r = await c.patch(f"{url}/{other['id']}", json={"name": f"chart {tag}"}, headers=w.B)
        assert r.status_code == 422
        r = await c.patch(f"{url}/{chart['id']}", json={"name": f"Chart {tag}", "items": []}, headers=w.B)
        assert r.status_code == 200, r.text

        # The list names every size; Company A sees none of B's charts.
        rows = (await c.get(url, headers=w.B)).json()["data"]
        assert all(i["size_name"] for ch in rows for i in ch["items"])
        assert not any(ch["id"] == chart["id"] for ch in (await c.get(url, headers=w.A)).json()["data"])
    _run(check, http=True)
