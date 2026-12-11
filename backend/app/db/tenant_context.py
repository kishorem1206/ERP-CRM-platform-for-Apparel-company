"""Tenant mode for a database session (row-level security backstop).

Once a company request has passed the identity check, its session is put in
tenant mode: every transaction it runs starts with

    SET LOCAL ROLE erp_app;
    SET LOCAL app.company_id = '<the signed-in company>';

so Postgres itself hides, and refuses to write, rows of any other company on
the tables that carry company_id (policies from migration 084_tenant_rls),
even if a query forgot its `WHERE company_id = ...`.

Both settings are transaction-local, so they are re-applied at the start of
each transaction (many endpoints commit mid-request) and vanish at its end;
a pooled connection never carries them into another request. Sessions that
are never put in tenant mode (login, cron, workers, seed, Platform Admin)
run exactly as before.

Only active when the DB_TENANT_RLS setting is on.
"""
from __future__ import annotations

import uuid

from sqlalchemy import event, text
from sqlalchemy.ext.asyncio import AsyncSession
from sqlalchemy.orm import Session

from app.core.config import settings

ROLE = "erp_app"
_KEY = "tenant_company_id"
_CONNS = "tenant_connections"


def _apply(connection, company_id: str) -> None:
    connection.exec_driver_sql(f"SET LOCAL ROLE {ROLE}")
    connection.execute(text("SELECT set_config('app.company_id', :c, true)"), {"c": company_id})


def _clear(connection) -> None:
    connection.exec_driver_sql("RESET ROLE")
    connection.execute(text("SELECT set_config('app.company_id', '', true)"))


@event.listens_for(Session, "after_begin")
def _on_begin(session: Session, transaction, connection) -> None:
    company_id = session.info.get(_KEY)
    if company_id:
        _apply(connection, company_id)
        session.info.setdefault(_CONNS, set()).add(connection)


@event.listens_for(Session, "after_transaction_end")
def _on_end(session: Session, transaction) -> None:
    # Normally the transaction's COMMIT/ROLLBACK already dropped the settings.
    # When the session runs inside an outer transaction it doesn't own (tests
    # wrap each one in a rolled-back transaction) they would outlive it, so
    # they are cleared on that outer transaction explicitly.
    if transaction.parent is not None or not session.info.get(_CONNS):
        return
    for connection in session.info.pop(_CONNS):
        if not connection.closed and connection.in_transaction() and not connection.invalidated:
            _clear(connection)


def tenant_company(session: AsyncSession) -> str | None:
    return session.sync_session.info.get(_KEY)


async def enter_tenant_mode(session: AsyncSession, company_id: uuid.UUID | str) -> None:
    """Restrict the rest of this session to one company's rows. No-op when
    DB_TENANT_RLS is off or the session is already in that mode."""
    if not settings.DB_TENANT_RLS:
        return
    company_id = str(uuid.UUID(str(company_id)))
    info = session.sync_session.info
    if info.get(_KEY) == company_id:
        return
    info[_KEY] = company_id
    if session.in_transaction():
        # The identity check already opened a transaction: switch it now.
        conn = await session.connection()
        await conn.run_sync(lambda c: _apply(c, company_id))
        info.setdefault(_CONNS, set()).add(conn.sync_connection)


async def leave_tenant_mode(session: AsyncSession) -> None:
    info = session.sync_session.info
    if info.pop(_KEY, None) is None:
        return
    if session.in_transaction():
        conn = await session.connection()
        await conn.run_sync(_clear)
    info.pop(_CONNS, None)
