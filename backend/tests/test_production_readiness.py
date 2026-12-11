"""Phase 6 production-readiness checks.

Run one test at a time: python -m pytest tests/test_production_readiness.py::<test> -q
"""
import asyncio
import uuid

import pytest
import structlog
from fastapi import Depends
from fastapi.routing import APIRoute
from sqlalchemy import text

from app.agents import history as chat_history
from app.core.config import settings
from app.db.session import engine
from app.main import app
from app.services.storage_quota import used_bytes
from tests.test_tenant_isolation import API, _run


def test_every_company_table_has_a_company_id_index():
    async def go():
        async with engine.connect() as conn:
            return (await conn.execute(text("""
                SELECT c.relname FROM pg_class c
                JOIN pg_attribute a ON a.attrelid = c.oid AND a.attname = 'company_id'
                WHERE c.relkind = 'r' AND c.relnamespace = 'public'::regnamespace
                  AND NOT EXISTS (SELECT 1 FROM pg_index i WHERE i.indrelid = c.oid AND i.indkey[0] = a.attnum)
                ORDER BY 1
            """))).scalars().all()
    assert asyncio.run(go()) == []


def test_chat_history_belongs_to_its_user_and_company(monkeypatch):
    """Another user sending someone's conversation id starts an empty chat
    and never sees (or adds to) the original."""
    seen = []

    async def fake_dispatch(**kw):
        seen.append(list(kw["history"]))
        return "ok"
    import app.api.v1.endpoints.agents as agents
    monkeypatch.setattr(agents, "_dispatch", fake_dispatch)

    keys = []

    async def check(c, w):
        r = await c.post(f"{API}/agents/chat", headers=w.B, json={"message": "hello from B"})
        assert r.status_code == 200, r.text
        cid = r.json()["conversation_id"]
        keys.extend([f"erp:chat:*:{cid}"])
        r = await c.post(f"{API}/agents/chat", headers=w.A, json={"message": "hi", "conversation_id": cid})
        assert r.status_code == 200, r.text
        r = await c.post(f"{API}/agents/chat", headers=w.B, json={"message": "again", "conversation_id": cid})
        assert r.status_code == 200, r.text
    try:
        _run(check)
    finally:
        async def cleanup():
            import redis.asyncio as aioredis
            r = aioredis.from_url(settings.REDIS_URL, decode_responses=True)
            try:
                for pattern in keys:
                    for k in await r.keys(pattern):
                        await r.delete(k)
            finally:
                await r.aclose()
        asyncio.run(cleanup())
    assert seen[0] == []                                  # B's first message
    assert seen[1] == []                                  # A gets nothing of B's chat
    assert [m["content"] for m in seen[2]] == ["hello from B", "ok"]  # B's chat untouched by A


def test_company_file_storage_limit(monkeypatch):
    monkeypatch.setattr(settings, "STORAGE_BACKEND", "db")

    async def check(c, w):
        used = await used_bytes(w.db, w.b.company)
        limit_mb = used // 1048576 + 1
        monkeypatch.setattr(settings, "COMPANY_STORAGE_LIMIT_MB", limit_mb)
        room = limit_mb * 1048576 - used
        form = {"entity_type": "fabric_production", "entity_id": str(w.prod)}
        r = await c.post(f"{API}/attachments/upload", headers=w.B, data=form,
                         files={"file": ("big.txt", b"x" * (room + 1), "text/plain")})
        assert r.status_code == 413, r.text
        assert "STORAGE_LIMIT" in r.text
        r = await c.post(f"{API}/attachments/upload", headers=w.B, data=form,
                         files={"file": ("small.txt", b"fits", "text/plain")})
        assert r.status_code == 200, r.text
        monkeypatch.setattr(settings, "COMPANY_STORAGE_LIMIT_MB", 0)    # 0 = no limit
        r = await c.post(f"{API}/attachments/upload", headers=w.B, data=form,
                         files={"file": ("big.txt", b"x" * (room + 1), "text/plain")})
        assert r.status_code == 200, r.text
    _run(check)


def test_request_logs_carry_company_and_user():
    import app.api.v1.tenant_guard as guard
    path = f"{API}/log-probe-{uuid.uuid4().hex[:6]}"

    async def probe():
        return structlog.contextvars.get_contextvars()
    app.add_api_route(path, probe, dependencies=[Depends(guard.tenant_guard)])
    seen = {}
    try:
        async def check(c, w):
            seen["ctx"] = (await c.get(path, headers=w.B)).json()
            seen["w"] = w
        _run(check)
    finally:
        app.router.routes[:] = [r for r in app.router.routes if not (isinstance(r, APIRoute) and r.path == path)]
    ctx, w = seen["ctx"], seen["w"]
    assert ctx["company_id"] == str(w.b.company)
    assert ctx["user_id"] == str(w.b.user)


@pytest.mark.parametrize("owner", ["c1:u1"])
def test_chat_history_key_includes_owner(owner):
    assert chat_history._key(owner, "conv") == "erp:chat:c1:u1:conv"
    assert chat_history.owner_of("c1", "u1") == owner
