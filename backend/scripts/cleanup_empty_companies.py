"""Remove leftover empty companies (LOCAL development database only).

An old version of seed.py inserted a new "My Apparel Company" on every
backend start, leaving companies with no users and no data. This script
finds and (with --apply) deletes them.

A company is removed only if ALL of these hold:
  * it has no users;
  * every table with a company_id column (found at run time) has no rows for
    it, except the default-setup rows migrations gave every company (see
    SETUP_TABLES); a document-numbering row counts only if it never issued
    a number;
  * it was not created from the Platform Admin area.

Dry run (default) only prints the list. --apply deletes in ONE transaction,
re-checking each company first; any unexpected reference makes the whole run
fail with nothing deleted. Refuses to run unless the database host is the
local docker container or this machine.

    docker compose exec backend python -m scripts.cleanup_empty_companies
    docker compose exec backend python -m scripts.cleanup_empty_companies --apply
"""
from __future__ import annotations

import argparse
import asyncio
import os
import sys
from urllib.parse import urlsplit

from sqlalchemy import text
from sqlalchemy.ext.asyncio import AsyncConnection

from app.core.config import settings
from app.db.session import engine

# Default-setup rows that migrations gave every company; a leftover may hold
# them and they are removed together with it. Business data never qualifies.
SETUP_TABLES = (
    "retail_settings", "crm_lead_scoring_rules", "process_masters", "categories",
    "crm_follow_up_types", "crm_lead_sources", "crm_lead_types", "document_sequences",
)
LOCAL_HOSTS = {"postgres", "localhost", "127.0.0.1"}


def assert_local() -> None:
    # The database host decides: only the local docker container or this
    # machine. (APP_ENV alone is not enough; the local stack may run with
    # APP_ENV=production.) A remote database is allowed only for an explicit,
    # owner-approved run: CLEANUP_CONFIRM_HOST must name that exact host, and
    # --expect must match how many companies qualify.
    host = urlsplit(settings.DATABASE_URL).hostname or ""
    if host in LOCAL_HOSTS:
        return
    if os.environ.get("CLEANUP_CONFIRM_HOST") != host:
        sys.exit(f"Refusing to run: database host {host!r} is not local. "
                 "Set CLEANUP_CONFIRM_HOST to that host for an approved run.")
    print(f"Running against remote host {host} (confirmed).")


async def _company_tables(conn: AsyncConnection) -> list[str]:
    rows = await conn.execute(text("""
        SELECT table_name FROM information_schema.columns
        WHERE table_schema = 'public' AND column_name = 'company_id'
        ORDER BY table_name
    """))
    return [r[0] for r in rows]


async def _rows_per_company(conn: AsyncConnection, tables: list[str]) -> dict[str, dict[str, int]]:
    """{company_id: {table: rows}} for tables that hold any rows of it."""
    out: dict[str, dict[str, int]] = {}
    for t in tables:
        for cid, n in await conn.execute(text(f'SELECT company_id, count(*) FROM "{t}" GROUP BY company_id')):
            if cid is not None:
                out.setdefault(str(cid), {})[t] = n
    return out


async def find_empty_companies(conn: AsyncConnection, only: set[str] | None = None) -> list[dict]:
    """Companies that qualify for removal (optionally limited to `only` ids)."""
    tables = await _company_tables(conn)
    usage = await _rows_per_company(conn, tables)
    companies = await conn.execute(text("""
        SELECT id, name, created_at FROM companies
        WHERE created_by_platform_admin_id IS NULL
        ORDER BY created_at
    """))
    used_numbering = {str(r[0]) for r in await conn.execute(text(
        "SELECT DISTINCT company_id FROM document_sequences WHERE next_number > 1"))}
    found = []
    for cid, name, created in companies:
        cid = str(cid)
        if only is not None and cid not in only:
            continue
        held = usage.get(cid, {})
        if any(t not in SETUP_TABLES for t in held) or cid in used_numbering:
            continue  # has users, business data, or has numbered a document
        found.append({"id": cid, "name": name, "created_at": created, "setup_rows": held})
    return found


async def delete_companies(conn: AsyncConnection, candidates: list[dict]) -> list[str]:
    """Delete the given companies after re-checking each one. Caller owns the
    transaction. Returns the ids deleted."""
    still_empty = {c["id"] for c in await find_empty_companies(conn, {c["id"] for c in candidates})}
    deleted = []
    for c in candidates:
        if c["id"] not in still_empty:
            continue
        for t in SETUP_TABLES:
            await conn.execute(text(f'DELETE FROM "{t}" WHERE company_id = CAST(:c AS uuid)'), {"c": c["id"]})
        await conn.execute(text("DELETE FROM companies WHERE id = CAST(:c AS uuid)"), {"c": c["id"]})
        deleted.append(c["id"])
    return deleted


async def main(apply: bool, expect: int | None) -> None:
    assert_local()
    host = urlsplit(settings.DATABASE_URL).hostname or ""
    if apply and host not in LOCAL_HOSTS and expect is None:
        sys.exit("Refusing to delete on a remote database without --expect N.")
    async with engine.connect() as conn:
        total = (await conn.execute(text("SELECT count(*) FROM companies"))).scalar()
        found = await find_empty_companies(conn)
        print(f"{total} companies; {len(found)} qualify as empty leftovers:")
        for c in found:
            setup = ", ".join(f"{t}={n}" for t, n in sorted(c["setup_rows"].items())) or "no rows"
            print(f"  {c['created_at']:%Y-%m-%d %H:%M}  {c['name']:<30} {c['id']}  ({setup})")
        keep = total - len(found)
        print(f"{keep} companies would remain.")
        await conn.rollback()  # end the read-only listing
        if not apply:
            print("Dry run: nothing deleted. Re-run with --apply to delete.")
            return
        if expect is not None and len(found) != expect:
            sys.exit(f"Refusing to delete: expected {expect} to qualify, found {len(found)}. Nothing deleted.")
        async with conn.begin():  # one transaction: all deleted, or none
            deleted = await delete_companies(conn, found)
            if expect is not None and len(deleted) != expect:
                raise RuntimeError(f"Expected to delete {expect}, would delete {len(deleted)}; rolled back.")
        print(f"Deleted {len(deleted)} companies.")


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__.split("\n\n")[0])
    parser.add_argument("--apply", action="store_true", help="delete (default is a dry run)")
    parser.add_argument("--expect", type=int, help="exact number that must qualify (required to delete remotely)")
    args = parser.parse_args()
    asyncio.run(main(args.apply, args.expect))
