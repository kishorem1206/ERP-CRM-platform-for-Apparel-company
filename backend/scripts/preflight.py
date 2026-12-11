"""Pre-deploy checks and rehearsal for the multi-company release.

Point DATABASE_URL at a NEON BRANCH (a copy of production), never at the
production branch itself. Run it through deploy/preflight.sh, which runs this
inside the backend container so the connection string stays in your shell.

    check     (default) read-only: the session is put in read-only mode.
              - pending migrations
              - duplicate emails (migration 082 refuses to run with them)
              - companies, their users and records; which look empty
              - whether the database user can create roles (for 084)
    rehearse  on the BRANCH only: counts every table's rows per company,
              runs `alembic upgrade head` and the seed exactly as the Render
              start script does, counts again and prints the difference;
              then signs in as each company's owner (in-process, no network)
              and loads a few pages, with row security off and on.

Prints counts, names and ids only; never the connection string or any secret.
"""
from __future__ import annotations

import asyncio
import os
import subprocess
import sys
from urllib.parse import urlsplit

from sqlalchemy import text
from sqlalchemy.ext.asyncio import AsyncConnection, create_async_engine

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

from app.core.config import normalize_database_url  # noqa: E402
from scripts.cleanup_empty_companies import SETUP_TABLES, _company_tables, _rows_per_company  # noqa: E402

PAGES = ["/api/v1/auth/me", "/api/v1/production/lots", "/api/v1/production/styles", "/api/v1/products",
         "/api/v1/purchase/vendors", "/api/v1/sales/invoices", "/api/v1/inventory/balance"]


def _url() -> str:
    url = os.environ.get("DATABASE_URL", "")
    if not url:
        sys.exit("DATABASE_URL is not set")
    return normalize_database_url(url)


def _host(url: str) -> str:
    return urlsplit(url.replace("+asyncpg", "")).hostname or "?"


async def _scalar(conn: AsyncConnection, sql: str, **p):
    return (await conn.execute(text(sql), p)).scalar()


async def check(conn: AsyncConnection) -> bool:
    await conn.execute(text("SET TRANSACTION READ ONLY"))
    ok = True
    print("\n== Migrations")
    current = await _scalar(conn, "SELECT version_num FROM alembic_version")
    heads = subprocess.run(["alembic", "heads"], capture_output=True, text=True).stdout.split()
    print(f"  database at {current}; code at {heads[0] if heads else '?'}")

    print("\n== Duplicate emails (migration 082 stops if any)")
    dups = (await conn.execute(text(
        "SELECT lower(email), count(*) FROM users GROUP BY lower(email) HAVING count(*) > 1 ORDER BY 1"))).all()
    for email, n in dups:
        print(f"  DUPLICATE {email} x{n}")
    if dups:
        ok = False
    else:
        print("  none")

    print("\n== Companies")
    tables = await _company_tables(conn)
    usage = await _rows_per_company(conn, tables)
    used_numbering = {str(r[0]) for r in await conn.execute(text(
        "SELECT DISTINCT company_id FROM document_sequences WHERE next_number > 1"))}
    rows = (await conn.execute(text("SELECT id, name, created_at FROM companies ORDER BY created_at"))).all()
    empty = 0
    for cid, name, created in rows:
        held = usage.get(str(cid), {})
        users = held.get("users", 0)
        business = sum(n for t, n in held.items() if t not in SETUP_TABLES and t != "users")
        looks_empty = not any(t not in SETUP_TABLES for t in held) and str(cid) not in used_numbering
        empty += looks_empty
        if not looks_empty:
            print(f"  IN USE  {name!r:40} {cid}  users={users} records={business} created={created:%Y-%m-%d}")
    print(f"  {len(rows)} companies, {len(rows) - empty} in use, {empty} look empty (no users, no records)")

    print("\n== Row security (migration 084)")
    can = (await conn.execute(text(
        "SELECT rolsuper, rolcreaterole FROM pg_roles WHERE rolname = current_user"))).one()
    exists = await _scalar(conn, "SELECT count(*) FROM pg_roles WHERE rolname = 'erp_app'")
    print(f"  user may create roles: {bool(can[0] or can[1])}; role erp_app exists: {bool(exists)}")
    if not (can[0] or can[1] or exists):
        print("  -> 084 will add no policies; keep DB_TENANT_RLS=false")

    size = await _scalar(conn, "SELECT pg_size_pretty(pg_database_size(current_database()))")
    print(f"\n== Database size: {size}")
    return ok


async def _counts(conn: AsyncConnection) -> dict[tuple[str, str], int]:
    out = {}
    tables = (await conn.execute(text(
        "SELECT table_name FROM information_schema.tables WHERE table_schema = 'public' AND table_type = 'BASE TABLE'"
    ))).scalars().all()
    company_tables = set(await _company_tables(conn))
    for t in tables:
        if t in company_tables:
            for cid, n in await conn.execute(text(f'SELECT company_id::text, count(*) FROM "{t}" GROUP BY 1')):
                out[(t, cid or "-")] = n
        else:
            out[(t, "*")] = await _scalar(conn, f'SELECT count(*) FROM "{t}"')
    return out


async def _smoke(url: str, rls: bool) -> bool:
    """Sign in as each company's owner in-process and load a few pages."""
    import httpx

    from app.core.config import settings
    from app.core.security import create_access_token
    from app.main import app

    settings.DB_TENANT_RLS = rls
    engine = create_async_engine(url)
    async with engine.connect() as conn:
        owners = (await conn.execute(text("""
            SELECT DISTINCT ON (u.company_id) u.id, u.company_id, c.name FROM users u
            JOIN companies c ON c.id = u.company_id
            WHERE u.is_active ORDER BY u.company_id, u.is_owner DESC, u.created_at
        """))).all()
        perms = (await conn.execute(text("SELECT code FROM permissions"))).scalars().all()
    await engine.dispose()
    ok = True
    transport = httpx.ASGITransport(app=app, raise_app_exceptions=False)
    async with httpx.AsyncClient(transport=transport, base_url="http://preflight") as c:
        for uid, cid, name in owners:
            tok = create_access_token({"sub": str(uid), "company_id": str(cid), "email": "preflight",
                                       "permissions": list(perms)})
            codes = [(await c.get(p, headers={"Authorization": f"Bearer {tok}"})).status_code for p in PAGES]
            bad = [p for p, s in zip(PAGES, codes) if s != 200]
            ok &= not bad
            print(f"  {'ok ' if not bad else 'BAD'} {name!r:40} {'' if not bad else bad}")
    return ok


async def rehearse(url: str) -> bool:
    engine = create_async_engine(url)
    async with engine.connect() as conn:
        before = await _counts(conn)
    print("\n== Running migrations and the seed (as deploy/render/start.sh does)")
    for cmd in (["alembic", "upgrade", "head"], [sys.executable, "-m", "app.db.seed"]):
        r = subprocess.run(cmd, capture_output=True, text=True)
        print(f"  {' '.join(cmd[-3:])}: exit {r.returncode}")
        if r.returncode != 0:
            print((r.stderr or r.stdout)[-2000:])
            await engine.dispose()
            return False
    async with engine.connect() as conn:
        after = await _counts(conn)
        names = {str(i): n for i, n in await conn.execute(text("SELECT id, name FROM companies"))}
        role = await _scalar(conn, "SELECT count(*) FROM pg_roles WHERE rolname = 'erp_app'")
        policies = await _scalar(conn, "SELECT count(*) FROM pg_policies WHERE policyname = 'tenant_isolation'")
    await engine.dispose()

    print("\n== What the deploy changed (table, company: before -> after)")
    changed = sorted(k for k in before.keys() | after.keys() if before.get(k, 0) != after.get(k, 0))
    for t, cid in changed:
        who = names.get(cid, cid)
        print(f"  {t:40} {who!s:30} {before.get((t, cid), 0)} -> {after.get((t, cid), 0)}")
    if not changed:
        print("  no rows added, changed in number, or removed")
    new_tables = sorted({t for t, _ in after} - {t for t, _ in before})
    if new_tables:
        print(f"  new tables: {', '.join(new_tables)}")
    print(f"\n== Row security: role erp_app={'yes' if role else 'no'}, policies={policies}")

    print("\n== Each company's owner loads pages (row security OFF)")
    ok = await _smoke(url, rls=False)
    if role and policies:
        print("\n== Same with row security ON")
        ok &= await _smoke(url, rls=True)
    return ok


async def main(mode: str) -> int:
    url = _url()
    print(f"Database host: {_host(url)}")
    if mode == "rehearse":
        if os.environ.get("PREFLIGHT_CONFIRM_HOST") != _host(url):
            print("Refusing to rehearse: set PREFLIGHT_CONFIRM_HOST to the host above to confirm it is a BRANCH.")
            return 2
        return 0 if await rehearse(url) else 1
    engine = create_async_engine(url)
    try:
        async with engine.connect() as conn:
            async with conn.begin():
                ok = await check(conn)
    finally:
        await engine.dispose()
    print("\nRESULT:", "ready" if ok else "NOT READY (see above)")
    return 0 if ok else 1


if __name__ == "__main__":
    sys.exit(asyncio.run(main(sys.argv[1] if len(sys.argv) > 1 else "check")))
