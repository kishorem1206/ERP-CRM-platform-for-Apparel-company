# Tenant isolation audit (Phase 5)

Date: 2026-12-10. Scope: the whole `/api/v1` API and the service layer, run against the local stack only. Production was not touched, and row-level security stays off there until Phase 6.

## 1. Summary

- **Every API route was called** as company A, using company B's real ids. That was 574 calls covering 495 route/method pairs, with 10 routes excluded (section 3). None of them returned, changed or attached to B's data.
- **5 problems were found and fixed** (section 5):
  - two cross-company gaps in upload and import form fields;
  - one read where the service relied on the guard alone;
  - one crash;
  - one check that went blind once RLS was on.
- **Database row-level security (RLS) was added** as a backstop beneath the app's own checks, on all 90 tables that carry `company_id`. It is on locally and off by default in production.
- **Three permanent test files were added**, so that a new route or table that skips the tenant checks fails the tests:
  - a route probe;
  - an id-field coverage test;
  - RLS tests.

## 2. How isolation works now (three layers)

1. **Tenant guard** (`app/api/v1/tenant_guard.py`) runs before every `/api/v1` endpoint.
   - It checks the token's user and company are still active.
   - It checks every record id in the path, the query string and the JSON body against the signed-in company.
   - An id belonging to another company gets a 404 "not found".
2. **Service scoping.** Every load by id filters on `company_id`, or goes through a parent that was already checked for the company.
3. **Postgres row-level security** (new: migration `084_tenant_rls`, `app/db/tenant_context.py`).
   - After the guard passes, the request's database session runs as the restricted role `erp_app`, with `app.company_id` set to the token's company. It is re-applied at the start of every transaction, so mid-request commits stay covered.
   - On the 90 company tables, Postgres then returns only that company's rows and refuses to write a row for another company, even for a query that forgot its `WHERE company_id`.
   - Login, refresh, cron, the Celery workers, the seed, migrations and the Platform Admin never enter tenant mode and work as before.
   - Switched on by the setting `DB_TENANT_RLS`.

## 3. Endpoints tested

`tests/test_cross_tenant_routes.py` reads the live OpenAPI schema, so new routes are picked up automatically. For every route and method:

- **The attack.** Company A calls the route with B's ids placed in the path, the query and the JSON body.
- **Pass rule.** The call is refused (401/403/404/422), or it succeeds without:
  - any of B's ids in the response;
  - any A row now pointing at a B id;
  - any change to B's rows (an md5 fingerprint of B's rows is taken before and after).
- **Control.** B makes the same call, to tell "isolated" apart from "simply broken".

Results with RLS on:

| | Count |
|---|---|
| Calls made | 574 |
| Route/method pairs | 495 |
| A refused (404 / 401 / 422 / 400) | 421 / 15 / 12 / 5 |
| A succeeded, with nothing of B's in the response and nothing of B's changed | 121 (100 × 200, 21 × 201) |
| Leaks | **0** |

Calls per module:

| Module | Calls | Module | Calls |
|---|---|---|---|
| production | 145 | purchase | 24 |
| crm | 113 | finance | 18 |
| retail | 44 | inventory | 18 |
| sales | 44 | whatsapp | 14 |
| master | 38 | platform | 14 |
| reports | 26 | admin | 13 |
| documents (PDFs) | 19 | auth | 11 |
| materials | 11 | products | 9 |
| attachments | 5 | notifications | 4 |
| health / root | 4 | | |

**Excluded** (10). These send real messages or call outside services, so they can't be called safely in a test. Their tenant handling was checked by reading the code instead:

- `POST /agents/chat`: the AI assistant. Its tools run through the same company-scoped services.
- `POST /sales/quotations/{id}/send`, `POST /crm/emails`, `POST /crm/email/smtp-config/test`: outbound email. The quotation id and lead ids are guard-checked, and the SMTP config is per company.
- `POST /whatsapp/send`, `POST /whatsapp/send-template`: outbound WhatsApp. Lead and customer ids are guard-checked.
- `GET`/`POST /whatsapp/webhook`: inbound from Meta, with no user token. Messages are matched to the single configured WhatsApp company.
- `POST /internal/cron/tick`, `GET /internal/cron/status`: protected by the cron secret, and work across all companies by design.

## 4. Modules reviewed in the service code

The doc's 14 areas were all reviewed: styles, products, yarn and fabric stock, warehouses, vendors, customers, PO/GRN/challan/invoice lines, lots and stages, payments, stock transactions and attachments. CRM, retail, reports and documents were reviewed as well.

A scan flagged 183 places that load records by id without a company filter nearby. Each was given a verdict:

| Verdict | Count | Meaning |
|---|---|---|
| Derived from a scoped record | 104 | The ids come from rows already loaded for the company, e.g. names for a lot's product ids. |
| Local enrichment | 38 | The same, built into a list first. |
| Caller-supplied id | 36 | Reviewed one by one, below. |
| System, auth or platform | 5 | Cross-company by design: login, cron, Platform Admin. |

Of the 36 caller-supplied ids:

- **Scoped by a company-checked parent.** For example, `fabric_stages._child` loads the row, then `_staged(row.production_id, company_id)` returns 404 for a foreign production. The same holds for `update_stage_size`, `_require_fabric_ready`, `remove_lead_product` (lead id) and `set_qualification_stage`.
- **Name lookups only**, for ids the guard already checked (`build_variant_sku`, `determine_tax`, `_resolve_product_name`).
- **The one real gap, CRM assignment history**, is fixed: see 5.1.
- **The HSN master is global by design**: see risk R1.

## 5. Vulnerabilities found and fixed

**5.1 CRM lead assignment history read any lead's history** (`endpoints/crm.py`). The service filtered on `lead_id` alone, and only the guard stopped a foreign lead. *Fix:* the query now joins the lead and requires `company_id` to match. *Test:* `test_tenant_audit_fixes.py::test_lead_history_is_company_scoped_without_the_guard`.

**5.2 Attachment upload accepted another company's record as its parent** (`endpoints/attachments.py`). `entity_id` arrives as a multipart form field, and the guard doesn't read multipart forms. *Fix:* the endpoint checks the entity belongs to the company, and an unknown entity type is checked against every company table. A foreign entity gets 404 and an invalid id gets 422. *Test:* `test_tenant_audit_fixes.py::test_attachment_cannot_be_put_on_another_company_record`.

**5.3 CRM lead import into another company's pipeline, stage or user** (`endpoints/crm.py`, `leads/import`). `pipeline_id`, `stage_id` and `assigned_to` arrive as form fields. *Fix:* the pipeline must belong to the company, the stage to that pipeline, and the assignee to the company, otherwise 404. *Test:* `test_tenant_audit_fixes.py::test_import_cannot_target_another_company_pipeline_or_user`.

**5.4 `GET /crm/assignable-users` crashed** (500) when a user had no full name. Not a leak, but found by the probe. *Fix:* the name falls back to the email.

**5.5 New guarantee, not a bug fix: database row-level security** (section 2, layer 3).

**5.6 Found while turning RLS on: ownership checks went blind in tenant mode** (`services/tenant.py`). `foreign_ids` decides an id is foreign by finding its row under another company. Under RLS, other companies' rows are invisible, so the check stopped finding them. The full suite caught it: an attachment could again be put on another company's record (5.2's test failed). The guard itself was unaffected, because it runs before tenant mode starts. *Fix:* in tenant mode, an id the company can't see counts as not its own, since a foreign row and a missing one look the same from inside. *Test:* `test_tenant_rls.py::test_ownership_checks_still_work_in_tenant_mode`.

Mutation checks (the safety nets are switched off on purpose, to prove the tests notice):

| Setup | Route probe result |
|---|---|
| Guard off, RLS off | 24 leaks (23 creates storing B ids, plus the assignment-history read) |
| Guard off, RLS on | 22 leaks, all of them creates storing a reference to a B id (see R2) |
| Guard on, RLS on | 0 leaks |
| RLS tests with `DB_TENANT_RLS` off | `test_raw_sql_without_company_filter_sees_only_own_rows` and `test_unscoped_query_in_a_request_is_contained` fail, as they should |

## 6. Automated tests

| File | Tests | What it proves |
|---|---|---|
| `tests/test_cross_tenant_routes.py` | 1 (574 calls) | No route lets A reach B. |
| `tests/test_tenant_field_coverage.py` | 2 | Every UUID field of every route (path, query, body, form) is checked by the guard, or is on a short reviewed list with a reason. A new unchecked field fails the test. |
| `tests/test_tenant_audit_fixes.py` | 3 | Regression tests for 5.1 to 5.3. |
| `tests/test_tenant_rls.py` | 8 | Covers:<br>• every company table has the policy;<br>• raw SQL sees only the company's own rows;<br>• cross-company insert, update and delete are refused;<br>• owner sessions see all companies;<br>• tenant mode survives commits and doesn't leak onto the connection;<br>• normal requests work;<br>• a careless unscoped endpoint is still contained;<br>• ownership checks still work in tenant mode. |
| Earlier phases' isolation tests | — | `test_tenant_isolation.py`, `test_auth_identity.py`, `test_platform_admin.py`, `test_company_onboarding.py` |

Full suite (one test per process, `DB_TENANT_RLS=true`): **98 passed, 0 failed.** An earlier run failed 1 test, which found 5.6; it passes now.

Migration `084_tenant_rls` was applied, rolled back and re-applied locally. Rolling it back removes every policy and the role.

## 7. Remaining risks

- **R1. The HSN master is global.**
  - `hsn_codes` has no `company_id`, and any company with master permissions can add, edit or delete HSN codes for everyone (`POST`/`PATCH`/`DELETE /master/hsn`).
  - This is shared reference data, not a data leak, but one tenant can change another's tax classification.
  - *Options:* make HSN edits Platform Admin only, or give each company its own HSN rows. Not changed: it is outside this phase's scope.
- **R2. RLS does not stop a row referencing another company's record.**
  - Postgres checks foreign keys as the table owner, and the policy only checks the new row's own `company_id`.
  - So creates that take ids in the body (23 endpoints) rely on the tenant guard alone. `test_tenant_field_coverage.py` keeps that guard complete.
  - *Option:* composite foreign keys `(company_id, id)`. That is a large schema change, so it is listed here, not done.
- **R3. Child tables without `company_id` (about 85, e.g. order lines, stage sizes, style parts) are not covered by RLS.**
  - They are reached only through company-checked parents, which the route probe verifies.
  - *Option:* add `company_id` to them, which is a data-touching migration.
- **R4. Form-field ids typed as plain strings** aren't seen by the coverage test, which recognises UUID-typed fields only. The three that exist were found and fixed by hand (5.2, 5.3).
- **R5. Permissions are copied into the access token** and can lag a role change by up to 15 minutes. Deactivation and suspension take effect immediately (Phase 2).
- **R6. Production readiness (Phase 6):**
  - Check that Neon allows `CREATE ROLE` and `GRANT` before turning on `DB_TENANT_RLS`. If it doesn't, the migration leaves a notice and adds no policies, and the app runs as today.
  - Check for duplicate emails before migration 082 runs.
- **R7. Nine routes return 500 to company B's own control calls** when given the probe's made-up request bodies: quotation convert, user roles, role permissions, create lead, lead stage, assignment rules, WhatsApp automation rules (create and update), and retail coupons.
  - These are input-validation bugs in B's own data, not isolation issues. They return 500 the same with or without RLS.
  - Not fixed in this phase.

## 8. Files changed in Phase 5

- **New:**
  - `backend/alembic/versions/084_tenant_rls.py`
  - `backend/app/db/tenant_context.py`
  - `backend/tests/test_cross_tenant_routes.py`
  - `backend/tests/test_tenant_field_coverage.py`
  - `backend/tests/test_tenant_audit_fixes.py`
  - `backend/tests/test_tenant_rls.py`
  - this report
- **Modified:**
  - `backend/app/api/v1/tenant_guard.py` (enters tenant mode after the checks)
  - `backend/app/core/config.py` (`DB_TENANT_RLS`, default off)
  - `.env.example` (documents the setting)
  - `backend/app/api/v1/endpoints/crm.py` (5.1, 5.3, 5.4)
  - `backend/app/api/v1/endpoints/attachments.py` (5.2)
  - `backend/app/services/tenant.py` (5.6)
  - `backend/tests/test_tenant_isolation.py` (fixture user gets a valid email and a real password hash)
- **Local only (not in the repo):** `.env` has `DB_TENANT_RLS=true`.
