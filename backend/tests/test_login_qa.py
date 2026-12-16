"""Login QA fixes (page 1): wrong passwords are counted and 5 lock the account for 15 minutes; a lock
that has run out starts the count again; an oversized password is refused; an unknown email costs
a password check like a known one.

Run: python -m pytest tests/test_login_qa.py -q
"""
import uuid

from sqlalchemy import text

import app.api.v1.endpoints.auth as auth
from app.core.security import hash_password
from tests.test_tenant_rls import API, _run

PASSWORD = "QaLogin#2026"


def _no_rate_limit(monkeypatch):
    async def allow(*a, **k):
        return True
    monkeypatch.setattr(auth, "check_rate_limit", allow)


async def _user(conn, company):
    uid, email = uuid.uuid4(), f"qa-login-{uuid.uuid4().hex[:8]}@apparel-erp-test.com"
    await conn.execute(text(
        "INSERT INTO users (id, company_id, email, hashed_password, is_active, created_at, updated_at) "
        "VALUES (:i, :c, :e, :h, true, now(), now())"), {"i": uid, "c": company, "e": email, "h": hash_password(PASSWORD)})
    return uid, email


def test_wrong_passwords_lock_the_account(monkeypatch):
    _no_rate_limit(monkeypatch)

    async def check(c, conn, w):
        uid, email = await _user(conn, w.b.company)
        state = lambda: conn.execute(text("SELECT failed_login_count, locked_until IS NOT NULL FROM users WHERE id = :i"), {"i": uid})  # noqa: E731
        login = lambda pw: c.post(f"{API}/auth/login", json={"email": email, "password": pw})  # noqa: E731

        for n in range(1, 5):
            r = await login("wrong-password")
            assert r.status_code == 401 and "Invalid credentials" in r.text, r.text
            assert tuple((await state()).one()) == (n, False)
        r = await login("wrong-password")
        assert r.status_code == 401 and "locked for 15 minutes" in r.text, r.text
        assert tuple((await state()).one()) == (5, True)
        # Locked: even the right password is refused.
        r = await login(PASSWORD)
        assert r.status_code == 401 and "locked" in r.text, r.text

        # The lock runs out: one wrong password starts the count again rather than locking straight away.
        await conn.execute(text("UPDATE users SET locked_until = now() - interval '1 minute' WHERE id = :i"), {"i": uid})
        r = await login("wrong-password")
        assert r.status_code == 401 and "Invalid credentials" in r.text, r.text
        assert tuple((await state()).one()) == (1, False)
        r = await login(PASSWORD)
        assert r.status_code == 200, r.text
        assert tuple((await state()).one()) == (0, False)
    _run(check, http=True)


def test_oversized_password_and_unknown_email(monkeypatch):
    _no_rate_limit(monkeypatch)
    spent = []
    real = auth._spend_password_check
    monkeypatch.setattr(auth, "_spend_password_check", lambda pw: (spent.append(1), real(pw)))

    async def check(c, conn, w):
        uid, email = await _user(conn, w.b.company)
        r = await c.post(f"{API}/auth/login", json={"email": email, "password": "a" * 5000})
        assert r.status_code == 422, (r.status_code, r.text[:200])
        r = await c.post(f"{API}/auth/login", json={"email": email, "password": "a" * 256})
        assert r.status_code == 401, r.text
        r = await c.post(f"{API}/auth/reset-password", json={"email": email, "otp": "123456", "new_password": "a" * 300})
        assert r.status_code == 422, (r.status_code, r.text[:200])
        r = await c.post(f"{API}/auth/login", json={"email": f"nobody-{uuid.uuid4().hex[:6]}@apparel-erp-test.com", "password": "x"})
        assert r.status_code == 401 and "Invalid credentials" in r.text
        assert spent == [1], spent
    _run(check, http=True)
