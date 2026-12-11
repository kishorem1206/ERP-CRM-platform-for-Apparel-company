# Production readiness and deployment plan (Phase 6)

Date: 2026-12-10. This covers the multi-company release (Phases 1–6, all uncommitted) going to the live Render + Neon + Cloudflare setup. **Nothing below has been run against production.** Each production step waits for your instruction.

## 1. Readiness checklist

Legend: **Ready**, or **Ready after a runbook step** (step number in brackets), or **Accepted risk**.

| Area | Status | Evidence / what to do |
|---|---|---|
| **Shared database and app architecture** | Ready | One Neon database for every company. Every company table carries `company_id`, and isolation has three layers: the tenant guard, service scoping and Postgres row security (see `docs/Tenant isolation audit.md`). No database per company, as the brief requires. Render runs one container (Next.js + FastAPI). |
| **Connection pooling** | Ready | Direct Neon URL, 5 + 5 connections, one uvicorn worker: right for the free tiers. Row security uses transaction-local settings, so it also works behind Neon's pooler if you switch later. |
| **Backups and restore** | Ready after step 2 | A Neon branch `pre-saas-2026-12` taken just before deploying is the restore point; restoring is a branch reset, or pointing `DATABASE_URL` at the branch. Check your Neon plan's point-in-time restore window in the console (Project settings → Storage). Rolling back the app needs no database change (section 3). |
| **Monitoring and logging** | Ready after step 3 (Sentry optional) | Logs are JSON (structlog) with a request id, and now carry `company_id` + `user_id` (or `platform_admin_id`) on every line, so one tenant's errors can be traced. Sentry is built in: set `SENTRY_DSN` to turn it on, and errors are tagged with the company. The cron worker's ticks are in the Cloudflare dashboard → Workers → Logs. |
| **Tenant resource limits** | Ready (new) / Accepted risk | **New:** each company may keep at most `COMPANY_STORAGE_LIMIT_MB` (default 200 MB) of files in the database (attachments + style pictures); past it, uploads get a clear 413. The login and 2FA rate limits already existed. **Accepted:** there's no per-company API rate limit or record cap yet; recommended once there are paying companies (section 4). |
| **File storage isolation** | Ready | Files live in Postgres rows carrying `company_id`, behind the guard, service checks and row security. An upload can't be attached to another company's record (audit fix 5.2). The optional S3/R2 backend prefixes files by company. |
| **Database performance** | Ready | The database is about 20 MB. Migration 085 adds `company_id` indexes to the 25 company tables that lacked one, so per-company queries (which row security adds to every query) stay index-backed as companies grow. |
| **Company activation and suspension** | Ready | Platform Admin → company → Suspend revokes all its sessions. Every request, refresh and websocket is refused, and login says the company is suspended. Activate restores access. Covered by `test_platform_admin.py` and `test_auth_identity.py`. |
| **Deployment and migration safety** | Ready after step 1 | Render runs `alembic upgrade head` and then the seed on every boot. All pending migrations (082–085) run in **one transaction**: any failure leaves Neon exactly as it was, and Render keeps serving the previous deploy. All four are additive, and the old code keeps working on the new schema. **Must check first:** 082 refuses to run if two users share an email, and the seed must add nothing unexpected to live data. `deploy/preflight.sh` checks both on a Neon branch. |
| **Row security in production** | Ready after step 6 | Migration 084 needs the database user to be able to create roles (Neon's owner role normally can; the pre-flight reports it). If it can't, 084 adds no policies and the app runs as today. `DB_TENANT_RLS` stays `false` for the first deploy and is switched on in step 6. Switching it off again is instant, with no deploy. |
| **AI assistant chat history** | Ready (fixed) | Chats are now stored per company and user. Someone else's conversation id gives an empty chat. |
| **Empty leftover companies** | Optional, step 7 | The pre-flight lists companies with no users and no records. None will be deleted without your approval. |

## 2. Deployment runbook

Every step that touches production happens only on your instruction.

**Step 1: Pre-flight on a Neon branch (production untouched)**
1. In the Neon console → Branches, create a branch from `main` named, for example, `preflight-2026-12`, and copy its connection string.
2. Locally: `NEON_BRANCH_URL='<branch url>' deploy/preflight.sh check`. This is read-only and reports:
   - duplicate emails;
   - companies in use or empty;
   - whether roles can be created;
   - the migrations due.
3. Then `NEON_BRANCH_URL='<branch url>' deploy/preflight.sh rehearse`. It asks you to retype the host, then:
   - runs the deploy's migrations and seed on the branch;
   - prints exactly which rows changed per company (expected: none, apart from new empty tables);
   - signs in as each company's owner and loads its pages, with row security off and on.
4. Send me the output; it contains no secrets. Fix any duplicates or surprises before going on, then delete the preflight branch.

*Rehearsed locally on 2026-12-10* on a copy of the local data, rolled back to the production migration state (081). The check said ready. The rehearsal ran 082→085 and the seed cleanly, with no existing rows changed. It created the role and 90 policies, and the company's pages loaded with row security off and on.

*Run on production data on 2026-12-11* (Neon branch `preflight-2026-12`, made from `production` and deleted afterwards).
- **Check (read-only):** ready.
  - Database at 081, code at 085.
  - No duplicate emails.
  - 62 companies: PERFECT APPAREL in use (3 users, 8,056 records), 61 empty.
  - The database user may create roles. The database is 25 MB.
- **Rehearsal:** 082→085 and the seed applied cleanly, with no existing rows changed in any table. The role `erp_app` and 90 policies were created. PERFECT APPAREL's pages loaded with row security off and on.

**Step 2: Backup.** In Neon, create the branch `pre-saas-2026-12` from `main` right before deploying. Keep it until the release has run for a week.

**Step 3: Render environment** (Dashboard → apparel-erp → Environment; you enter the values, I never see them):

| Key | Value |
|---|---|
| `PLATFORM_ADMIN_EMAIL` | your Platform Owner email (created once on boot) |
| `PLATFORM_ADMIN_PASSWORD` | a strong password; you can turn on 2FA after the first login |
| `DB_TENANT_RLS` | `false` for now |
| `COMPANY_STORAGE_LIMIT_MB` | optional, defaults to 200 |
| `SENTRY_DSN` | optional, from a free Sentry project |

**Step 4: Commit and push**, only when you say so.
- Excluded from the commit: `deploy/cloudflare-cron/.wrangler/` and `docs/Retail sales section.md`. Your local `.env` is git-ignored.
- Render then builds and boots: migrations, the seed, the health check.
- Watch the Render log for `[start] applying database migrations` and `[start] starting web`.

**Step 5: Smoke test production**
- `GET /api/v1/health` is ok.
- Sign in as PERFECT APPAREL's admin. Open lots, styles, purchase orders, invoices and stock, and download one PDF.
- Sign in at `/platform/login` as the Platform Owner, and check the company list shows PERFECT APPAREL as Active.
- The Cloudflare worker's next tick returns `last_status: ok`.

**Step 6: Turn on row security.** Set `DB_TENANT_RLS=true`, let Render restart, and repeat step 5. If anything misbehaves, set it back to `false`: that's a restart, not a deploy.

**Step 7 (optional, needs your approval):** remove the empty leftover companies listed by the pre-flight, using `backend/scripts/cleanup_empty_companies.py`. Its guard deliberately refuses non-local databases, so it would need a one-run change approved by you.

## 3. Rollback

| What went wrong | Do this |
|---|---|
| The deploy fails during migrations | Nothing to do: the migration transaction rolls back, and Render keeps the old deploy serving. Read the log, fix, and redeploy. |
| The new app misbehaves after it's live | **First** mark the database as being at the old code's revision, so the old image's boot-time `alembic upgrade head` has nothing to do (otherwise it stops on "can't locate revision 085" and the rollback won't start). With the new code checked out, run `docker compose run --rm --no-deps -e DATABASE_URL backend alembic stamp 081_fabric_stages_packing_sizes`, with `DATABASE_URL` set to production in your shell. This changes only the version marker; the schema stays as it is. **Then** use Render → Deploys → previous deploy → **Rollback**. The old code runs fine on the new schema (082–085 only add a column with a default, tables, indexes and policies the old code never uses). **Before deploying the new code again**, run the same command with `alembic stamp 085_company_id_indexes`. |
| Row security causes trouble | Set `DB_TENANT_RLS=false` (a restart). |
| Data damaged | Restore from the Neon branch `pre-saas-2026-12`. |
| Remove the schema changes entirely (not normally needed) | `alembic downgrade 081_fabric_stages_packing_sizes`. This drops the platform tables, the email index, the policies and the role. Run it only after rolling back the app. |

## 4. Recommendations for later (not part of this release)

- **Paid tiers:** the Render free instance sleeps and has 512 MB, and Neon free has 0.5 GB. Move up before onboarding paying companies. A second uvicorn worker becomes possible with more memory.
- **Files in Cloudflare R2** (`STORAGE_BACKEND=s3`) instead of the database once storage grows. The per-company quota then guards R2 instead. It would need the same check added for the S3 path.
- **Per-company API rate limits and record caps**, tied to a subscription plan.
- **Remaining isolation items** from the audit:
  - HSN master edits (global);
  - composite foreign keys or `company_id` on child tables, to extend row security;
  - the nine 500s on malformed input.
- **Uptime alert:** a free monitor (for example UptimeRobot) on `/api/v1/health`.
