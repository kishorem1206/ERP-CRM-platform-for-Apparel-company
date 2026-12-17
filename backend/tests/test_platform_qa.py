"""Platform owner QA fixes (pages 7–10).

Run one test at a time: python -m pytest tests/test_platform_qa.py::<test> -q
"""
import uuid
from datetime import datetime, timedelta, timezone

from sqlalchemy import text

from app.core.security import create_platform_token, hash_password
from tests.test_tenant_rls import API, _run


async def platform_headers(conn) -> dict:
    """A throwaway platform admin with a live session (inside the test's transaction)."""
    aid, sid = uuid.uuid4(), uuid.uuid4()
    expires = datetime.now(timezone.utc) + timedelta(hours=1)
    await conn.execute(text("INSERT INTO platform_admins (id, email, hashed_password, is_active) VALUES (:i, :e, :h, true)"),
                       {"i": aid, "e": f"qa-platform-{aid.hex[:8]}@apparel-erp-test.com", "h": hash_password("Platform#QA2026")})
    await conn.execute(text("INSERT INTO platform_sessions (id, admin_id, expires_at, created_at) VALUES (:s, :a, :x, now())"),
                       {"s": sid, "a": aid, "x": expires})
    return {"Authorization": "Bearer " + create_platform_token(aid, sid, expires)}


def test_company_search_is_literal():
    """Page 7: % and _ in the search are matched as typed."""
    async def check(c, conn, w):
        h = await platform_headers(conn)
        await conn.execute(text("UPDATE companies SET name = :n WHERE id = :i"), {"n": "QA 100% Cotton_Mills", "i": w.b.company})
        names = lambda r: [x["name"] for x in r.json()["data"]]  # noqa: E731
        r = await c.get(f"{API}/platform/companies", headers=h, params={"search": "%"})
        assert r.status_code == 200 and names(r) == ["QA 100% Cotton_Mills"], names(r)
        r = await c.get(f"{API}/platform/companies", headers=h, params={"search": "n_m"})
        assert names(r) == ["QA 100% Cotton_Mills"], names(r)
        r = await c.get(f"{API}/platform/companies", headers=h, params={"search": "cotton_"})
        assert names(r) == ["QA 100% Cotton_Mills"], names(r)
        r = await c.get(f"{API}/platform/companies", headers=h, params={"search": "cottonxmills"})
        assert names(r) == [], names(r)
    _run(check, http=True)


def test_company_details_are_checked():
    """Page 8 (and 9's edit): lengths fit the columns, formats are real, one company per GSTIN."""
    async def check(c, conn, w):
        h = await platform_headers(conn)
        tag = uuid.uuid4().hex[:5].upper()
        letters = "".join(chr(65 + int(ch, 16) % 26) for ch in tag)
        gstin = f"33{letters}1234F1Z5"
        new = lambda **kw: c.post(f"{API}/platform/companies", headers=h, json={  # noqa: E731
            "name": f"QA Check {tag}", "admin_email": f"qa-check-{uuid.uuid4().hex[:8]}@apparel-erp-test.com", **kw})
        for kw in ({"name": "Q" * 201}, {"gstin": "GST1800BGSJJ"}, {"gstin": "33ABCDE1234F1Z55"}, {"pan": "ABC123"},
                   {"pincode": "60AB01"}, {"phone": "call me maybe"}, {"email": "not-an-email"},
                   {"website": "example"}, {"city": "C" * 101}, {"gstin": gstin, "pan": "ZZZZZ9999Z"}):
            r = await new(**kw)
            assert r.status_code == 422, (kw, r.status_code, r.text[:200])
        r = await new(gstin=gstin.lower(), pan=gstin[2:12], pincode="641601", phone="+91 98765-43210",
                      email="office@example.com", website="https://example.com")
        assert r.status_code == 201, r.text
        cid = r.json()["data"]["company"]["id"]
        stored = (await conn.execute(text("SELECT gstin, state_code FROM companies WHERE id = :i"), {"i": cid})).one()
        assert tuple(stored) == (gstin, 33), stored
        r = await new(gstin=gstin)
        assert r.status_code == 409 and "already has GSTIN" in r.text, r.text
        # Editing: the same rules, and another company's GSTIN is refused.
        r = await c.patch(f"{API}/platform/companies/{w.b.company}", headers=h, json={"gstin": gstin})
        assert r.status_code == 409, r.text
        r = await c.patch(f"{API}/platform/companies/{w.b.company}", headers=h, json={"pincode": "12"})
        assert r.status_code == 422, r.text
        r = await c.patch(f"{API}/platform/companies/{cid}", headers=h, json={"gstin": gstin, "city": "Tiruppur"})
        assert r.status_code == 200, r.text
    _run(check, http=True)


def test_platform_owner_can_help_a_locked_out_user():
    """Page 9: a new temporary password (lock cleared, sessions ended, must change) and 2FA off;
    a user of another company is 404; an unknown company is 404."""
    async def check(c, conn, w):
        h = await platform_headers(conn)
        uid = uuid.uuid4()
        email = f"qa-help-{uid.hex[:8]}@apparel-erp-test.com"
        await conn.execute(text(
            "INSERT INTO users (id, company_id, email, hashed_password, is_active, failed_login_count, locked_until, "
            "totp_enabled, totp_secret, created_at, updated_at) VALUES (:i, :c, :e, :h, true, 5, now() + interval '10 minutes', "
            "true, 'JBSWY3DPEHPK3PXP', now(), now())"),
            {"i": uid, "c": w.b.company, "e": email, "h": hash_password("Forgotten#2026")})
        await conn.execute(text("INSERT INTO refresh_tokens (user_id, token_hash, expires_at, created_at) "
                                "VALUES (:u, :t, now() + interval '1 day', now())"), {"u": uid, "t": uuid.uuid4().hex})
        base = f"{API}/platform/companies/{w.b.company}/users/{uid}"

        r = await c.post(f"{base}/temporary-password", headers=h)
        assert r.status_code == 200, r.text
        temp = r.json()["data"]["temporary_password"]
        row = (await conn.execute(text("SELECT must_change_password, failed_login_count, locked_until FROM users WHERE id = :i"), {"i": uid})).one()
        assert tuple(row) == (True, 0, None), row
        open_tokens = (await conn.execute(text("SELECT count(*) FROM refresh_tokens WHERE user_id = :u AND revoked_at IS NULL"), {"u": uid})).scalar()
        assert open_tokens == 0
        r = await c.post(f"{API}/auth/login", json={"email": email, "password": temp})
        assert r.status_code == 200 and r.json()["data"].get("requires_2fa") is True, r.text   # 2FA is still on

        r = await c.post(f"{base}/turn-off-2fa", headers=h)
        assert r.status_code == 200, r.text
        tf = (await conn.execute(text("SELECT totp_enabled, totp_secret FROM users WHERE id = :i"), {"i": uid})).one()
        assert tuple(tf) == (False, None), tf
        r = await c.post(f"{API}/auth/login", json={"email": email, "password": temp})
        assert r.status_code == 200 and r.json()["data"]["must_change_password"] is True, r.text

        # Wrong company / unknown company / unknown user
        assert (await c.post(f"{API}/platform/companies/{w.a_company}/users/{uid}/temporary-password", headers=h)).status_code == 404
        assert (await c.post(f"{API}/platform/companies/{uuid.uuid4()}/users/{uid}/turn-off-2fa", headers=h)).status_code == 404
        assert (await c.post(f"{API}/platform/companies/{w.b.company}/users/{uuid.uuid4()}/temporary-password", headers=h)).status_code == 404
        # Company sessions can't use it.
        assert (await c.post(f"{base}/temporary-password", headers=w.B)).status_code in (401, 403)
    _run(check, http=True)


def test_platform_account_password_and_2fa():
    """Page 10: the Platform Owner changes their password (other sessions end; wrong ones limited);
    2FA setup needs the password and draws its QR here; turning it off needs a current code."""
    import pyotp
    import redis.asyncio as aioredis

    from app.core.config import settings

    async def check(c, conn, w):
        h = await platform_headers(conn)
        aid = (await conn.execute(text("SELECT admin_id FROM platform_sessions ORDER BY created_at DESC LIMIT 1"))).scalar()
        other = uuid.uuid4()
        await conn.execute(text("INSERT INTO platform_sessions (id, admin_id, expires_at, created_at) VALUES (:s, :a, now() + interval '1 hour', now())"),
                           {"s": other, "a": aid})
        post = lambda path, body: c.post(f"{API}/platform/auth/{path}", headers=h, json=body)  # noqa: E731
        red = aioredis.from_url(settings.REDIS_URL)
        try:
            assert (await post("change-password", {"current_password": "Platform#QA2026", "new_password": "short"})).status_code == 422
            r = await post("change-password", {"current_password": "Wrong#Pass1", "new_password": "Platform#QA2027x"})
            assert r.status_code == 400 and "incorrect" in r.text
            r = await post("change-password", {"current_password": "Platform#QA2026", "new_password": "Platform#QA2027x"})
            assert r.status_code == 200, r.text
            revoked = (await conn.execute(text("SELECT revoked_at IS NOT NULL FROM platform_sessions WHERE id = :s"), {"s": other})).scalar()
            assert revoked is True, "other platform sessions are signed out"
            assert (await c.get(f"{API}/platform/auth/me", headers=h)).status_code == 200, "this session stays"

            assert (await post("2fa/setup", {})).status_code == 422
            r = await post("2fa/setup", {"password": "Wrong#Pass2"})
            assert r.status_code == 400 and "incorrect" in r.text, r.text
            r = await post("2fa/setup", {"password": "Platform#QA2027x"})
            assert r.status_code == 200, r.text
            secret, qr = r.json()["data"]["secret"], r.json()["data"]["qr"]
            assert qr.startswith("data:image/svg+xml") and secret not in qr
            assert (await post("2fa/enable", {"code": pyotp.TOTP(secret).now()})).status_code == 200
            assert (await post("2fa/disable", {"password": "Platform#QA2027x"})).status_code == 422
            wrong = "000000" if pyotp.TOTP(secret).now() != "000000" else "111111"
            assert (await post("2fa/disable", {"password": "Platform#QA2027x", "code": wrong})).status_code == 400
            # Wrong passwords share one limit (two already above): 2 more → 400, then 429.
            for i in range(2):
                assert (await post("2fa/disable", {"password": f"Guess#{i}x", "code": pyotp.TOTP(secret).now()})).status_code == 400
            assert (await post("2fa/disable", {"password": "Guess#9x", "code": pyotp.TOTP(secret).now()})).status_code == 429
            await red.delete(f"erp:fail:platform-password:{aid}")
            assert (await post("2fa/disable", {"password": "Platform#QA2027x", "code": pyotp.TOTP(secret).now()})).status_code == 200
        finally:
            await red.delete(f"erp:fail:platform-password:{aid}")
            await red.aclose()
    _run(check, http=True)
