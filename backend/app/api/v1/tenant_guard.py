"""Router-wide tenant guard.

Before any /api/v1 endpoint runs, every record id in the URL path, the query
string and the JSON body is checked against the signed-in user's company
(taken from the access token). An id that belongs to another company gets a
404 "not found", exactly like a missing record, so one company can neither
read, change, nor attach its own records to another company's data.

Requests without a valid access token are passed through untouched: login,
the cron secret, webhooks and health checks have no tenant, and the
endpoint's own authentication still rejects anything else. A token whose user
is deactivated, or whose company is suspended, gets a 401 here.
"""
from __future__ import annotations

import json
import uuid

from fastapi import Depends, HTTPException, status
from starlette.requests import HTTPConnection, Request

from app.api.v1.deps import active_identity_for
from app.core.logging import bind_request_owner
from app.core.security import decode_token
from app.db.session import get_db
from app.db.tenant_context import enter_tenant_mode
from app.services.tenant import FIELD_TABLES, PLURALS, foreign_ids

_MAX_BODY = 2_000_000  # don't parse very large bodies (file uploads are multipart anyway)


def _access_payload(conn: HTTPConnection) -> dict | None:
    auth = conn.headers.get("authorization") or ""
    token = auth[7:] if auth.lower().startswith("bearer ") else conn.query_params.get("token")
    if not token:
        return None
    payload = decode_token(token)
    if not payload or payload.get("type") != "access" or not payload.get("company_id"):
        return None
    try:
        uuid.UUID(payload["company_id"])
    except ValueError:
        return None
    return payload


def _walk(value, out: list, key: str | None = None, depth: int = 0) -> None:
    if depth > 8:
        return
    if isinstance(value, dict):
        for k, v in value.items():
            _walk(v, out, k, depth + 1)
    elif isinstance(value, list):
        for v in value:
            _walk(v, out, key, depth + 1)
    elif key is not None and isinstance(value, str) and (key in FIELD_TABLES or key in PLURALS):
        out.append((key, value))


async def tenant_guard(conn: HTTPConnection, db=Depends(get_db)) -> None:
    if not isinstance(conn, Request):
        return  # WebSockets check their own token (see notifications.ws_identity)
    payload = _access_payload(conn)
    if payload is None:
        return
    # A deactivated user or a suspended company is stopped here, before any
    # id is looked up. The result is shared with get_current_user.
    ident = await active_identity_for(conn, db, payload)
    if ident is None:
        raise HTTPException(status_code=status.HTTP_401_UNAUTHORIZED,
                            detail={"code": "UNAUTHORIZED", "message": "Session ended. Please sign in again."},
                            headers={"WWW-Authenticate": "Bearer"})
    company_id = ident.company_id
    bind_request_owner(company_id=company_id, user_id=ident.user_id)
    refs: list[tuple[str, str]] = []
    for k, v in conn.path_params.items():
        if k in FIELD_TABLES:
            refs.append((k, str(v)))
    for k, v in conn.query_params.multi_items():
        if k in FIELD_TABLES or k in PLURALS:
            refs.append((k, v))
    if isinstance(conn, Request) and conn.method in ("POST", "PUT", "PATCH", "DELETE"):
        ctype = conn.headers.get("content-type", "")
        if ctype.startswith("application/json"):
            raw = await conn.body()  # cached by Starlette; the endpoint reads the same bytes
            if raw and len(raw) <= _MAX_BODY:
                try:
                    _walk(json.loads(raw), refs)
                except ValueError:
                    pass  # the endpoint's own validation reports bad JSON
    if refs:
        bad = await foreign_ids(db, company_id, refs)
        if bad:
            name = bad[0].replace("_id", "").replace("_", " ").strip().capitalize() or "Record"
            raise HTTPException(status_code=status.HTTP_404_NOT_FOUND,
                                detail={"code": "NOT_FOUND", "message": f"{name} not found"})
    # From here on Postgres row security limits this request to its own
    # company (when DB_TENANT_RLS is on). Done after the id check above,
    # which has to see other companies' rows to recognise a foreign id.
    await enter_tenant_mode(db, company_id)
