"""Regression tests for the Phase 5 audit findings.

1. Lead assignment history was filtered by lead id only (its rows have no
   company); it relied on the tenant guard alone.
2. Attachment upload took entity_id from a form field (unseen by the guard)
   without checking it, so a file could be attached to another company's record.
3. CRM lead import took pipeline_id / stage_id / assigned_to from form fields
   without checking them.

Run one test at a time: python -m pytest tests/test_tenant_audit_fixes.py::<test> -q
"""
from uuid import uuid4

from sqlalchemy import text

import app.api.v1.tenant_guard as guard
from tests.test_tenant_isolation import _run

API = "/api/v1"


async def _b_crm(w):
    """A pipeline, stage, lead and assignment-history row in company B."""
    db, c = w.db, w.b.company
    pipeline, stage, lead = uuid4(), uuid4(), uuid4()
    await db.execute(text("INSERT INTO crm_pipelines (id, company_id, name, is_default, rotten_days) "
                          "VALUES (:i, :c, 'Audit Pipeline', false, 30)"), {"i": pipeline, "c": c})
    await db.execute(text("INSERT INTO crm_pipeline_stages (id, pipeline_id, name, code, probability, sort_order, is_won, is_lost) "
                          "VALUES (:i, :p, 'New', 'new', 10, 1, false, false)"), {"i": stage, "p": pipeline})
    await db.execute(text("INSERT INTO crm_leads (id, company_id, title, status, pipeline_id, stage_id) "
                          "VALUES (:i, :c, 'B only lead', 'open', :p, :s)"), {"i": lead, "c": c, "p": pipeline, "s": stage})
    await db.execute(text("INSERT INTO crm_lead_assignment_history (id, lead_id, changed_at) VALUES (:i, :l, now())"),
                     {"i": uuid4(), "l": lead})
    await db.commit()
    return pipeline, stage, lead


def test_lead_history_is_scoped_even_without_the_guard():
    async def check(client, w):
        _, _, lead = await _b_crm(w)
        assert len((await client.get(f"{API}/crm/leads/{lead}/assignment-history", headers=w.B)).json()["data"]) == 1
        real = guard.foreign_ids

        async def nothing_foreign(*a, **k):
            return []
        guard.foreign_ids = nothing_foreign  # as if the guard missed it
        try:
            r = await client.get(f"{API}/crm/leads/{lead}/assignment-history", headers=w.A)
        finally:
            guard.foreign_ids = real
        assert r.status_code == 200 and r.json()["data"] == []
    _run(check)


def test_cannot_attach_a_file_to_another_companys_record():
    async def check(client, w):
        files = {"file": ("note.txt", b"from A", "text/plain")}
        for entity_type, entity_id in (("fabric_production", w.prod), ("production_lot", w.lot),
                                       ("production_stage", w.stage), ("purchase_order", w.po.id)):
            r = await client.post(f"{API}/attachments/upload", headers=w.A, files=files,
                                  data={"entity_type": entity_type, "entity_id": str(entity_id)})
            assert r.status_code == 404, (entity_type, r.status_code, r.text)
        n = (await w.db.execute(text("SELECT count(*) FROM file_attachments WHERE company_id = :a"), {"a": w.a_company})).scalar()
        assert n == 0
        # B can still attach to its own record.
        r = await client.post(f"{API}/attachments/upload", headers=w.B, files=files,
                              data={"entity_type": "fabric_production", "entity_id": str(w.prod)})
        assert r.status_code == 200, r.text
        r = await client.post(f"{API}/attachments/upload", headers=w.B, files=files,
                              data={"entity_type": "fabric_production", "entity_id": "not-an-id"})
        assert r.status_code == 422
    _run(check)


def test_cannot_import_leads_into_another_companys_pipeline():
    async def check(client, w):
        pipeline, stage, _ = await _b_crm(w)
        csv = b"title,name\nImported lead,Someone\n"
        r = await client.post(f"{API}/crm/leads/import", headers=w.A, files={"file": ("leads.csv", csv, "text/csv")},
                              data={"pipeline_id": str(pipeline), "stage_id": str(stage)})
        assert r.status_code == 404, r.text
        assert (await w.db.execute(text("SELECT count(*) FROM crm_leads WHERE company_id = :a"), {"a": w.a_company})).scalar() == 0
        # B's own pipeline with a user of B as assignee is accepted, but not A's user.
        a_user = (await w.db.execute(text("SELECT id FROM users WHERE company_id = :a"), {"a": w.a_company})).scalar()
        r = await client.post(f"{API}/crm/leads/import", headers=w.B, files={"file": ("leads.csv", csv, "text/csv")},
                              data={"pipeline_id": str(pipeline), "stage_id": str(stage), "assigned_to": str(a_user)})
        assert r.status_code == 404, r.text
        r = await client.post(f"{API}/crm/leads/import", headers=w.B, files={"file": ("leads.csv", csv, "text/csv")},
                              data={"pipeline_id": str(pipeline), "stage_id": str(stage)})
        assert r.status_code == 201, r.text
    _run(check)
