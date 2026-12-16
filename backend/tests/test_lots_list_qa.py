"""Production lot QA fixes D-113: what a lot may be created or edited with.

Run: python -m pytest tests/test_lots_list_qa.py -q
"""
import uuid

from sqlalchemy import text

from tests.test_tenant_rls import API, _run


def test_lot_create_rules():
    async def check(c, conn, w):
        url = f"{API}/production/lots"
        size = (await conn.execute(text("SELECT id FROM sizes WHERE company_id = :c LIMIT 1"), {"c": w.b.company})).scalar()
        bad = [
            {"planned_qty": -5},
            {"planned_qty": 10, "planned_weight_kg": -1},
            {"planned_qty": 10, "pieces_per_box": 0},
            {"planned_qty": 10, "target_sp": -1},
            {"planned_qty": 10, "order_ref": "R" * 101},
            {"planned_qty": 10, "season": "S" * 51},
            {"planned_qty": 10, "lot_number": "L" * 51},
            {"planned_qty": 10, "sizes": [{"size_id": str(size), "planned_qty": -3}]},
            {"planned_qty": 10, "additional_costs": [{"description": "x", "basis": "lumpsum", "rate": -5}]},
            {"planned_qty": 10, "additional_costs": [{"description": "   ", "basis": "lumpsum", "rate": 5}]},
            {"planned_qty": 10, "additional_costs": [{"description": "D" * 201}]},
        ]
        for body in bad:
            r = await c.post(url, json=body, headers=w.B)
            assert r.status_code == 422, (body, r.status_code, r.text[:200])

        # Blank text is stored as nothing; a blank lot number is generated.
        tag = uuid.uuid4().hex[:6]
        r = await c.post(url, json={"planned_qty": 10, "lot_number": "  ", "order_ref": f"  QA {tag} ", "season": " "}, headers=w.B)
        assert r.status_code == 201, r.text
        lot = r.json()["data"]
        assert lot["lot_number"].strip() and lot["order_ref"] == f"QA {tag}" and lot["season"] is None

        # Edits follow the same limits.
        for body in ({"pieces_per_box": 0}, {"season": "S" * 51}, {"target_sp": -1}, {"actual_selling_price": -1}):
            r = await c.patch(f"{url}/{lot['id']}", json=body, headers=w.B)
            assert r.status_code == 422, (body, r.status_code)

        # The list pages; every lot can be reached.
        r = await c.get(url, params={"page_size": 1}, headers=w.B)
        meta = r.json()["meta"]
        assert meta["total"] >= 1 and len(r.json()["data"]) == 1
    _run(check, http=True)
