"""Password reset QA fixes (pages 2–3): codes come from `secrets`; 5 wrong codes void the code; the
reset endpoint is rate-limited; a password that is too short doesn't use the code up; the forgot
answer is the same for known and unknown emails.

Run: python -m pytest tests/test_password_reset_qa.py -q
"""
import uuid

from sqlalchemy import text

import app.api.v1.endpoints.auth as auth
import app.core.security as security
from app.core.security import hash_password, store_otp
from tests.test_tenant_rls import API, _run


def test_codes_come_from_a_secure_source(monkeypatch):
    monkeypatch.setattr(security.secrets, "randbelow", lambda n: 42)
    assert security.generate_otp() == "000042"


def test_reset_rules(monkeypatch):
    limited = []

    async def limit(key, limit, window):
        limited.append(key)
        return not key.startswith("reset:blocked")
    monkeypatch.setattr(auth, "check_rate_limit", limit)

    async def check(c, conn, w):
        email = f"qa-reset-{uuid.uuid4().hex[:8]}@apparel-erp-test.com"
        await conn.execute(text(
            "INSERT INTO users (id, company_id, email, hashed_password, is_active, created_at, updated_at) "
            "VALUES (:i, :c, :e, :h, true, now(), now())"),
            {"i": uuid.uuid4(), "c": w.b.company, "e": email, "h": hash_password("Original#2026")})
        reset = lambda code, pw: c.post(f"{API}/auth/reset-password", json={"email": email, "otp": code, "new_password": pw})  # noqa: E731

        # The same answer for a known and an unknown email.
        known = (await c.post(f"{API}/auth/forgot-password", json={"email": email})).json()
        unknown = (await c.post(f"{API}/auth/forgot-password", json={"email": f"x{email}"})).json()
        assert known.get("message") == unknown.get("message"), (known, unknown)

        # Too short: refused, and the code still works.
        await store_otp(email, "135790")
        r = await reset("135790", "short")
        assert r.status_code == 400 and "at least 8" in r.text, r.text
        r = await reset("135790", "NewPass#2026")
        assert r.status_code == 200, r.text

        # Five wrong codes void the real one.
        await store_otp(email, "246802")
        for i in range(5):
            assert (await reset(f"10000{i}", "NewPass#2026")).status_code == 400
        r = await reset("246802", "NewPass#2026")
        assert r.status_code == 400 and "ask for a new one" in r.text, r.text

        # A new code works again; the attempts are rate-limited by IP.
        await store_otp(email, "112233")
        assert (await reset("112233", "Another#2026")).status_code == 200
        assert any(k.startswith("reset:") for k in limited), limited
    _run(check, http=True)


def test_reset_code_is_emailed(monkeypatch, caplog):
    """With SMTP set, the code goes by email (through a local SMTP server here), never to the log; an
    unknown email gets the same answer and no mail; a mail server that is down changes nothing for the caller."""
    import asyncio
    import logging
    import re

    from app.core.config import settings

    async def allow(*a, **k):
        return True
    monkeypatch.setattr(auth, "check_rate_limit", allow)
    received: list[str] = []

    async def smtp_sink(reader, writer):
        writer.write(b"220 qa-sink\r\n")
        await writer.drain()
        data, buf = False, []
        while line := await reader.readline():
            if data:
                if line.rstrip(b"\r\n") == b".":
                    data = False
                    received.append(b"".join(buf).decode())
                    buf = []
                    writer.write(b"250 OK\r\n")
                else:
                    buf.append(line)
                    continue
            else:
                cmd = line[:4].upper()
                if cmd in (b"EHLO", b"HELO"):
                    writer.write(b"250-qa-sink\r\n250 OK\r\n")
                elif cmd == b"DATA":
                    data = True
                    writer.write(b"354 go ahead\r\n")
                elif cmd == b"QUIT":
                    writer.write(b"221 bye\r\n")
                    await writer.drain()
                    break
                else:
                    writer.write(b"250 OK\r\n")
            await writer.drain()
        writer.close()

    async def check(c, conn, w):
        server = await asyncio.start_server(smtp_sink, "127.0.0.1", 0)
        port = server.sockets[0].getsockname()[1]
        for k, v in (("SMTP_HOST", "smtp://127.0.0.1/"), ("SMTP_PORT", port), ("SMTP_USERNAME", ""),
                     ("SMTP_PASSWORD", ""), ("SMTP_FROM", "Apparel ERP <no-reply@qa.test>"), ("SMTP_USE_TLS", False)):
            monkeypatch.setattr(settings, k, v)
        monkeypatch.setattr(settings, "APP_ENV", "production")
        email = f"qa-mail-{uuid.uuid4().hex[:8]}@apparel-erp-test.com"
        await conn.execute(text(
            "INSERT INTO users (id, company_id, email, hashed_password, is_active, created_at, updated_at) "
            "VALUES (:i, :c, :e, :h, true, now(), now())"),
            {"i": uuid.uuid4(), "c": w.b.company, "e": email, "h": hash_password("Original#2026")})
        try:
            with caplog.at_level(logging.INFO):
                known = await c.post(f"{API}/auth/forgot-password", json={"email": email})
                unknown = await c.post(f"{API}/auth/forgot-password", json={"email": f"x{email}"})
                await asyncio.sleep(0.2)
            assert known.status_code == unknown.status_code == 200 and known.json()["message"] == unknown.json()["message"]
            assert "otp" not in (known.json().get("data") or {}), known.json()
            assert len(received) == 1, received
            mail = received[0]
            assert f"To: {email}" in mail and "Subject: Your password reset code" in mail and "no-reply@qa.test" in mail, mail
            code = re.search(r"code is (\d{6})", mail).group(1)
            assert code not in caplog.text, "the code must not be logged when it is emailed"
            r = await c.post(f"{API}/auth/reset-password", json={"email": email, "otp": code, "new_password": "Emailed#2026"})
            assert r.status_code == 200, r.text
        finally:
            server.close()
            await server.wait_closed()

        # Mail server down: the same answer, the failure logged without the code.
        caplog.clear()
        with caplog.at_level(logging.ERROR):
            r = await c.post(f"{API}/auth/forgot-password", json={"email": email})
        assert r.status_code == 200 and r.json()["message"] == known.json()["message"]
        assert "could not be sent" in caplog.text and not re.search(r"\b\d{6}\b", caplog.text), caplog.text
    _run(check, http=True)
