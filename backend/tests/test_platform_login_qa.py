"""Platform login QA fixes (page 6): a lock that has run out starts the count again; the lock
message says how long; an oversized password is refused; an unknown email costs a password check.

Run: python -m pytest tests/test_platform_login_qa.py -q
"""
import uuid

from sqlalchemy import text

import app.api.v1.endpoints.platform as platform
from app.core.security import hash_password
from tests.test_tenant_rls import API, _run

PW = "Platform#QA2026"


def test_platform_login_rules(monkeypatch):
    async def allow(*a, **k):
        return True
    monkeypatch.setattr(platform, "check_rate_limit", allow)
    spent = []
    real = platform._spend_password_check
    monkeypatch.setattr(platform, "_spend_password_check", lambda pw: (spent.append(1), real(pw)))

    async def check(c, conn, w):
        aid, email = uuid.uuid4(), f"qa-platform-{uuid.uuid4().hex[:8]}@apparel-erp-test.com"
        await conn.execute(text("INSERT INTO platform_admins (id, email, hashed_password, is_active) VALUES (:i, :e, :h, true)"),
                           {"i": aid, "e": email, "h": hash_password(PW)})
        state = lambda: conn.execute(text("SELECT failed_login_count, locked_until IS NOT NULL FROM platform_admins WHERE id = :i"), {"i": aid})  # noqa: E731
        login = lambda pw: c.post(f"{API}/platform/auth/login", json={"email": email, "password": pw})  # noqa: E731

        for _ in range(4):
            assert (await login("wrong-pass")).status_code == 401
        r = await login("wrong-pass")
        assert r.status_code == 401 and "locked for 15 minutes" in r.text, r.text
        assert tuple((await state()).one()) == (5, True)
        await conn.execute(text("UPDATE platform_admins SET locked_until = now() - interval '1 minute' WHERE id = :i"), {"i": aid})
        r = await login("wrong-pass")
        assert r.status_code == 401 and "Invalid credentials" in r.text, r.text
        assert tuple((await state()).one()) == (1, False)
        assert (await login(PW)).status_code == 200

        assert (await login("a" * 5000)).status_code == 422
        r = await c.post(f"{API}/platform/auth/login", json={"email": f"x{email}", "password": "x"})
        assert r.status_code == 401 and spent == [1], spent
    _run(check, http=True)
