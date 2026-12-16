"""Two-factor QA fixes (page 5): setting up 2FA needs the password; the QR is drawn here (the secret
never goes to an outside service); turning 2FA off needs the password and a current code; wrong
passwords share the per-user limit.

Run: python -m pytest tests/test_two_factor_qa.py -q
"""
import uuid

import pyotp
import redis.asyncio as aioredis
from sqlalchemy import text

from app.core.config import settings
from app.core.security import create_access_token, hash_password
from tests.test_tenant_rls import API, _run

PW = "Start#Pass2026"


def test_two_factor_needs_the_account_holder():
    async def check(c, conn, w):
        uid = uuid.uuid4()
        await conn.execute(text(
            "INSERT INTO users (id, company_id, email, hashed_password, is_active, created_at, updated_at) "
            "VALUES (:i, :c, :e, :h, true, now(), now())"),
            {"i": uid, "c": w.b.company, "e": f"qa-2fa-{uid.hex[:8]}@apparel-erp-test.com", "h": hash_password(PW)})
        h = {"Authorization": "Bearer " + create_access_token(
            {"sub": str(uid), "company_id": str(w.b.company), "email": "t", "permissions": []})}
        post = lambda path, body: c.post(f"{API}/auth/2fa/{path}", headers=h, json=body)  # noqa: E731

        async def clear():
            red = aioredis.from_url(settings.REDIS_URL)
            await red.delete(f"erp:fail:password:{uid}")
            await red.aclose()
        try:
            assert (await post("setup", {})).status_code == 422
            r = await post("setup", {"password": "Wrong#Pass1"})
            assert r.status_code == 400 and "incorrect" in r.text, r.text
            r = await post("setup", {"password": PW})
            assert r.status_code == 200, r.text
            data = r.json()["data"]
            secret, qr = data["secret"], data["qr"]
            assert qr.startswith("data:image/svg+xml") and "http" not in qr.split(",", 1)[0] and secret not in qr, qr[:80]
            assert (await post("enable", {"code": pyotp.TOTP(secret).now()})).status_code == 200

            # Off needs the password and a current code.
            assert (await post("disable", {"password": PW})).status_code == 422
            wrong = "000000" if pyotp.TOTP(secret).now() != "000000" else "111111"
            r = await post("disable", {"password": PW, "code": wrong})
            assert r.status_code == 400 and "code is wrong" in r.text, r.text
            on = (await conn.execute(text("SELECT totp_enabled FROM users WHERE id = :i"), {"i": uid})).scalar()
            assert on is True

            # Wrong passwords (one already, above) reach the shared limit.
            for i in range(3):
                assert (await post("disable", {"password": f"Guess#{i}xx", "code": pyotp.TOTP(secret).now()})).status_code == 400
            r = await post("disable", {"password": "Guess#9xx", "code": pyotp.TOTP(secret).now()})
            assert r.status_code == 429, r.text
            await clear()
            r = await post("disable", {"password": PW, "code": pyotp.TOTP(secret).now()})
            assert r.status_code == 200, r.text
            on = (await conn.execute(text("SELECT totp_enabled FROM users WHERE id = :i"), {"i": uid})).scalar()
            assert on is False
        finally:
            await clear()
    _run(check, http=True)
