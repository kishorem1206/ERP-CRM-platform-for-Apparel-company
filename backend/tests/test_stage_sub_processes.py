"""Lot stage sub-processes (change request, 17 Dec 2026): a lot copies its style's sub-processes onto
each stage; they can be added, priced, edited and removed on the lot without touching the style; a
rate outside a sub-process's band needs a reason; the stage's rate is the total of its sub-process
rates, so its cost follows; a closed lot can't be changed; another company gets 404.

Run: python -m pytest tests/test_stage_sub_processes.py -q
"""
import uuid
from decimal import Decimal

from sqlalchemy import text

from tests.test_reports_qa import _token
from tests.test_tenant_rls import API, _run

PERMS = ["production.view", "production.create", "production.edit"]


def test_stage_sub_processes():
    async def check(c, conn, w):
        h = _token(w.b.user, w.b.company, PERMS)
        tag = uuid.uuid4().hex[:6]
        style, proc = uuid.uuid4(), uuid.uuid4()
        await conn.execute(text("INSERT INTO styles (id, company_id, name, code) VALUES (:i, :c, :n, :k)"),
                           {"i": style, "c": w.b.company, "n": f"QA Sub Tee {tag}", "k": f"QS{tag}"})
        await conn.execute(text("INSERT INTO style_processes (id, style_id, seq, process_name, min_rate, max_rate, planned_rate) "
                                "VALUES (:i, :s, 0, 'Stitching', 4, 8, 6)"), {"i": proc, "s": style})
        await conn.execute(text(
            "INSERT INTO style_sub_processes (style_process_id, seq, name, min_rate, max_rate, planned_rate) VALUES "
            "(:p, 0, 'Power Table', 2, 3, 2.5), (:p, 1, 'Overlock', 1, 2, 1.5)"), {"p": proc})

        r = await c.post(f"{API}/production/lots", headers=h, json={"style_id": str(style), "planned_qty": 100})
        assert r.status_code in (200, 201), r.text
        lot = r.json()["data"]
        stage = next(s for s in lot["stages"] if s["stage_name"] == "Stitching")
        sid = stage["id"]
        subs = {x["name"]: x for x in stage["sub_processes"]}
        assert set(subs) == {"Power Table", "Overlock"} and all(x["from_style"] for x in subs.values()), stage["sub_processes"]
        assert stage["rate_per_pc"] is None and not stage["rate_from_sub_processes"]

        # 100 pieces through the stage, so amounts are rate × 100.
        await conn.execute(text("UPDATE production_stages SET input_qty = 100, output_qty = 100 WHERE id = :i"), {"i": sid})
        url = f"{API}/production/stages/{sid}/sub-processes"

        # Rates inside the band: the stage's rate is their total, and its cost follows.
        r = await c.patch(f"{url}/{subs['Power Table']['id']}", headers=h, json={"rate_per_pc": 2.5})
        assert r.status_code == 200, r.text
        r = await c.patch(f"{url}/{subs['Overlock']['id']}", headers=h, json={"rate_per_pc": 1.5})
        st = r.json()["data"]
        assert Decimal(str(st["rate_per_pc"])) == 4 and st["rate_from_sub_processes"], st
        assert Decimal(str(st["bill_amount"])) == 400, st["bill_amount"]
        assert {x["name"]: Decimal(str(x["amount"])) for x in st["sub_processes"]} == {"Power Table": 250, "Overlock": 150}

        # Outside the band: refused without a reason, kept and flagged with one.
        r = await c.patch(f"{url}/{subs['Overlock']['id']}", headers=h, json={"rate_per_pc": 3})
        assert r.status_code == 422 and "outside its band" in r.text, r.text
        r = await c.patch(f"{url}/{subs['Overlock']['id']}", headers=h, json={"rate_per_pc": 3, "rate_reason": "Urgent order, night shift"})
        st = r.json()["data"]
        ov = next(x for x in st["sub_processes"] if x["name"] == "Overlock")
        assert ov["out_of_band"] and ov["rate_reason"] == "Urgent order, night shift" and Decimal(str(st["rate_per_pc"])) == Decimal("5.5")
        # Back inside the band: the reason goes.
        r = await c.patch(f"{url}/{subs['Overlock']['id']}", headers=h, json={"rate_per_pc": 2})
        ov = next(x for x in r.json()["data"]["sub_processes"] if x["name"] == "Overlock")
        assert not ov["out_of_band"] and ov["rate_reason"] is None

        # Added on the lot (optional): its own band; a duplicate name and a reversed band are refused.
        r = await c.post(url, headers=h, json={"name": "Helper", "min_rate": 0.5, "max_rate": 1, "rate_per_pc": 0.75})
        assert r.status_code == 201, r.text
        st = r.json()["data"]
        helper = next(x for x in st["sub_processes"] if x["name"] == "Helper")
        assert not helper["from_style"] and Decimal(str(st["rate_per_pc"])) == Decimal("5.25"), st["rate_per_pc"]
        assert (await c.post(url, headers=h, json={"name": "helper"})).status_code == 422
        assert (await c.post(url, headers=h, json={"name": "Trim", "min_rate": 5, "max_rate": 2})).status_code == 422

        # The stage's own rate can't be set over its sub-processes.
        r = await c.patch(f"{API}/production/stages/{sid}", headers=h, json={"rate_per_pc": 9})
        assert r.status_code == 422 and "sub-process rates" in r.text, r.text

        # The style is untouched.
        n = (await conn.execute(text("SELECT count(*) FROM style_sub_processes WHERE style_process_id = :p"), {"p": proc})).scalar()
        assert n == 2

        # Removing priced ones lowers the rate; removing the last priced one clears it.
        r = await c.delete(f"{url}/{helper['id']}", headers=h)
        assert Decimal(str(r.json()["data"]["rate_per_pc"])) == Decimal("4.5")
        for k in ("Power Table", "Overlock"):
            r = await c.patch(f"{url}/{subs[k]['id']}", headers=h, json={"rate_per_pc": None})
        st = r.json()["data"]
        assert st["rate_per_pc"] is None and not st["rate_from_sub_processes"] and st["bill_amount"] is None, st

        # Another company: 404. A closed lot: no changes.
        assert (await c.post(url, headers=w.A, json={"name": "X"})).status_code == 404
        await conn.execute(text("UPDATE production_lots SET status = 'completed' WHERE id = :i"), {"i": lot["id"]})
        r = await c.post(url, headers=h, json={"name": "Late"})
        assert r.status_code == 422 and "completed" in r.text, r.text
    _run(check, http=True)
