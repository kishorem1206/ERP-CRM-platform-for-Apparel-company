"""Production lot detail QA fixes D-118..D-123: what the actions on a lot accept.

Run: python -m pytest tests/test_lot_detail_qa.py -q
"""
import uuid
from datetime import date, timedelta

from tests.test_tenant_rls import API, _run

TODAY = date.today()
YESTERDAY = (TODAY - timedelta(days=1)).isoformat()


def test_lot_detail_rules():
    async def check(c, conn, w):
        P = f"{API}/production"
        tag = uuid.uuid4().hex[:6]
        # A lot with no style has no fabric gate, so stage entries can be logged straight away.
        r = await c.post(f"{P}/lots", json={"planned_qty": 10, "order_ref": f"QA L20 {tag}"}, headers=w.B)
        assert r.status_code == 201, r.text
        lot = r.json()["data"]
        L = lot["id"]

        # ── Add stage ──
        for body in (
            {"stage_type": "making", "stage_name": "   "},
            {"stage_type": "making", "stage_name": "S" * 101},
            {"stage_type": "making", "stage_name": "QA", "planned_qty": -1},
            {"stage_type": "making", "stage_name": "QA", "rate_per_pc": -2},
        ):
            r = await c.post(f"{P}/lots/{L}/stages", json=body, headers=w.B)
            assert r.status_code == 422, (body, r.status_code, r.text[:200])
        r = await c.post(f"{P}/lots/{L}/stages", json={"stage_type": "making", "stage_name": f"  QA Stage {tag} "}, headers=w.B)
        assert r.status_code == 201, r.text
        stage = r.json()["data"]
        assert stage["stage_name"] == f"QA Stage {tag}"
        S = stage["id"]

        # ── Edit stage ──
        for body in ({"rate_per_pc": -1}, {"planned_qty": -1}, {"stage_name": " "}):
            r = await c.patch(f"{P}/stages/{S}", json=body, headers=w.B)
            assert r.status_code == 422, (body, r.status_code)

        # ── Entries ──
        e = f"{P}/stages/{S}/entries"
        for body in (
            {"entry_date": TODAY.isoformat(), "pieces_in": 5, "pieces_out": -1},
            {"entry_date": TODAY.isoformat(), "pieces_in": 5, "rejected": -1},
            {"entry_date": TODAY.isoformat(), "pieces_in": 5, "input_weight_kg": -1},
            {"entry_date": TODAY.isoformat(), "pieces_in": 5, "operator": "O" * 201},
            {"entry_date": TODAY.isoformat(), "pieces_in": 5, "machine": "M" * 101},
        ):
            r = await c.post(e, json=body, headers=w.B)
            assert r.status_code == 422, (body, r.status_code, r.text[:200])
        r = await c.post(e, json={"entry_date": TODAY.isoformat(), "pieces_in": 10, "pieces_out": 6, "rejected": 2}, headers=w.B)
        assert r.status_code == 201, r.text
        # 6 + 3 good + 2 rejected = 11 > the 10 that came in.
        r = await c.post(e, json={"entry_date": TODAY.isoformat(), "pieces_out": 3}, headers=w.B)
        assert r.status_code == 422 and "can't be more than the 10" in r.text, r.text
        r = await c.post(e, json={"entry_date": TODAY.isoformat(), "pieces_out": 2}, headers=w.B)
        assert r.status_code == 201, r.text

        # ── Costs and actuals ──
        r = await c.post(f"{P}/lots/{L}/additional-costs", json={"description": "QA freight", "basis": "lumpsum", "rate": 5}, headers=w.B)
        assert r.status_code == 201, r.text
        cost = r.json()["data"]["id"]
        r = await c.patch(f"{P}/lots/additional-costs/{cost}", json={"actual_amount": -1}, headers=w.B)
        assert r.status_code == 422

        # ── Mistake log ──
        m = f"{P}/lots/{L}/mistake-logs"
        base = {"mistake_date": TODAY.isoformat(), "description": "QA mistake"}
        assert (await c.post(m, json={**base, "description": "  "}, headers=w.B)).status_code == 422
        assert (await c.post(m, json={**base, "process_name": "P" * 101}, headers=w.B)).status_code == 422
        r = await c.post(m, json={**base, "stage_id": str(uuid.uuid4())}, headers=w.B)
        assert r.status_code == 422 and "BAD_STAGE" in r.text, r.text
        r = await c.post(m, json={**base, "staff_id": str(uuid.uuid4())}, headers=w.B)
        assert r.status_code == 422 and "BAD_STAFF" in r.text, r.text
        r = await c.post(f"{P}/lots", json={"planned_qty": 1, "order_ref": f"QA L20 other {tag}"}, headers=w.B)
        other = r.json()["data"]["id"]
        r = await c.post(f"{P}/lots/{other}/stages", json={"stage_type": "making", "stage_name": "Other"}, headers=w.B)
        r = await c.post(m, json={**base, "stage_id": r.json()["data"]["id"]}, headers=w.B)
        assert r.status_code == 422 and "BAD_STAGE" in r.text, "a stage of another lot"
        r = await c.post(m, json={**base, "stage_id": S}, headers=w.B)
        assert r.status_code == 201, r.text

        # ── Workers ──
        assert (await c.post(f"{P}/workers", json={"name": "QA W", "daily_rate": -1}, headers=w.B)).status_code == 422
        assert (await c.post(f"{P}/workers", json={"name": "  "}, headers=w.B)).status_code == 422
        r = await c.post(f"{P}/workers", json={"name": f"QA Worker {tag}"}, headers=w.B)
        assert r.status_code == 201, r.text
        worker = r.json()["data"]["id"]

        # ── Job-work challan: can't come back before it went out ──
        r = await c.post(f"{P}/lots/{L}/stages", json={"stage_type": "making", "stage_name": f"QA JW {tag}",
                                                       "assignment_type": "internal_worker", "worker_id": worker}, headers=w.B)
        assert r.status_code == 201, r.text
        jw = r.json()["data"]["id"]
        assert (await c.post(f"{P}/stages/{jw}/challans", json={"worker_id": worker, "out_date": TODAY.isoformat(), "out_qty": 0}, headers=w.B)).status_code == 422
        r = await c.post(f"{P}/stages/{jw}/challans", json={"worker_id": worker, "out_date": TODAY.isoformat(), "out_qty": 4}, headers=w.B)
        assert r.status_code == 201, r.text
        ch = r.json()["data"]["id"]
        r = await c.patch(f"{P}/stages/challans/{ch}/receive", json={"in_date": YESTERDAY, "in_qty": 4}, headers=w.B)
        assert r.status_code == 422, r.text
        assert (await c.patch(f"{P}/stages/challans/{ch}/receive", json={"in_date": TODAY.isoformat(), "in_qty": -1}, headers=w.B)).status_code == 422

        # ── Fabric processing: input above 0, can't finish before it started ──
        fp = f"{P}/lots/{L}/fabric-processing"
        assert (await c.post(fp, json={"process_type": "dyeing", "in_date": TODAY.isoformat(), "input_kg": 0}, headers=w.B)).status_code == 422
        assert (await c.post(fp, json={"process_type": "dyeing", "in_date": TODAY.isoformat(), "input_kg": 5, "rate_per_kg": -1}, headers=w.B)).status_code == 422
        r = await c.post(fp, json={"process_type": "dyeing", "in_date": TODAY.isoformat(), "input_kg": 5}, headers=w.B)
        assert r.status_code == 201, r.text
        entry = r.json()["data"]["id"]
        r = await c.patch(f"{P}/fabric-processing/{entry}/complete", json={"out_date": YESTERDAY, "output_kg": 5}, headers=w.B)
        assert r.status_code in (400, 422) and "BAD_DATE" in r.text, r.text
        assert (await c.patch(f"{P}/fabric-processing/{entry}/complete", json={"out_date": TODAY.isoformat(), "output_kg": -1}, headers=w.B)).status_code == 422
        r = await c.patch(f"{P}/fabric-processing/{entry}/complete", json={"out_date": TODAY.isoformat(), "output_kg": 5}, headers=w.B)
        assert r.status_code == 200, r.text
        r = await c.patch(f"{P}/fabric-processing/{entry}", json={"out_date": YESTERDAY}, headers=w.B)
        assert r.status_code in (400, 422) and "BAD_DATE" in r.text, r.text

        # ── Another company can't touch this lot ──
        assert (await c.get(f"{P}/lots/{L}", headers=w.A)).status_code == 404
        assert (await c.post(f"{P}/stages/{S}/entries", json={"entry_date": TODAY.isoformat(), "pieces_in": 1}, headers=w.A)).status_code in (403, 404)
    _run(check, http=True)
