"""Size-wise Accepted/Rejected/Rework on a production stage: a save must stick.

Run one test at a time: python -m pytest tests/test_stage_size_save.py::<test> -q
"""
from uuid import uuid4

import pytest
from sqlalchemy import text

from app.core.config import settings
from tests.test_tenant_rls import API, _run


async def _sized_stage(conn, w):
    """Give company B's lot stage one size with 86 pieces in."""
    size = uuid4()
    await conn.execute(text("INSERT INTO sizes (id, company_id, name) VALUES (:i, :c, :n)"),
                       {"i": size, "c": w.b.company, "n": f"S{size.hex[:6]}"})
    await conn.execute(text("INSERT INTO production_stage_sizes (id, production_stage_id, size_id, input_qty, updated_at) "
                            "VALUES (:i, :s, :z, 86, now())"), {"i": uuid4(), "s": w.stage, "z": size})
    return size


@pytest.mark.parametrize("rls", [False, True])
def test_saved_size_quantities_show_on_the_lot(monkeypatch, rls):
    monkeypatch.setattr(settings, "DB_TENANT_RLS", rls)

    async def check(c, conn, w):
        size = await _sized_stage(conn, w)
        r = await c.patch(f"{API}/production/stages/{w.stage}/sizes/{size}", headers=w.B,
                          json={"accepted_qty": 80, "rejected_qty": 4, "rework_qty": 0, "defect_reason": None})
        assert r.status_code == 200, r.text
        assert r.json()["data"]["pending_qty"] == 2

        lot = (await c.get(f"{API}/production/lots/{w.lot}", headers=w.B)).json()["data"]
        stage = next(s for s in lot["stages"] if s["id"] == str(w.stage))
        row = next(z for z in stage["sizes"] if z["size_id"] == str(size))
        assert (row["accepted_qty"], row["rejected_qty"], row["pending_qty"]) == (80, 4, 2)
    _run(check, http=True)
