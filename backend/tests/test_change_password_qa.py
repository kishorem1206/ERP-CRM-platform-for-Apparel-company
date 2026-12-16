"""Change password QA fixes (page 4): wrong current passwords are limited per user (5 in 15 minutes
→ 429, and while limited even the right one waits); a temporary password can't be kept.

Run: python -m pytest tests/test_change_password_qa.py -q
"""
import uuid

import redis.asyncio as aioredis
from sqlalchemy import text

from app.core.config import settings
from app.core.security import create_access_token, hash_password
from tests.test_tenant_rls import API, _run

TEMP = "Temp#Pass2026"


def test_wrong_current_passwords_are_limited():
    async def check(c, conn, w):
        uid = uuid.uuid4()
        await conn.execute(text(
            "INSERT INTO users (id, company_id, email, hashed_password, is_active, must_change_password, created_at, updated_at) "
            "VALUES (:i, :c, :e, :h, true, true, now(), now())"),
            {"i": uid, "c": w.b.company, "e": f"qa-cp-{uid.hex[:8]}@apparel-erp-test.com", "h": hash_password(TEMP)})
        h = {"Authorization": "Bearer " + create_access_token(
            {"sub": str(uid), "company_id": str(w.b.company), "email": "t", "permissions": []})}
        change = lambda cur, new: c.post(f"{API}/auth/change-password", headers=h, json={"current_password": cur, "new_password": new})  # noqa: E731
        try:
            r = await change(TEMP, TEMP)
            assert r.status_code == 400 and "different from the temporary" in r.text, r.text
            assert (await change(TEMP, "x" * 300)).status_code == 422
            for i in range(4):
                r = await change(f"Wrong#{i}pass", "MyOwn#Pass2026")
                assert r.status_code == 400 and "incorrect" in r.text, (i, r.text)
            r = await change("Wrong#5pass", "MyOwn#Pass2026")
            assert r.status_code == 429 and "Try again in 15 minutes" in r.text, r.text
            r = await change(TEMP, "MyOwn#Pass2026")
            assert r.status_code == 429, "while limited, even the right password waits"

            # Once the window has passed (cleared here), the right password works and the flag is cleared.
            red = aioredis.from_url(settings.REDIS_URL)
            await red.delete(f"erp:fail:password:{uid}")
            await red.aclose()
            r = await change(TEMP, "MyOwn#Pass2026")
            assert r.status_code == 200, r.text
            assert (await conn.execute(text("SELECT must_change_password FROM users WHERE id = :i"), {"i": uid})).scalar() is False
        finally:
            red = aioredis.from_url(settings.REDIS_URL)
            await red.delete(f"erp:fail:password:{uid}")
            await red.aclose()
    _run(check, http=True)
