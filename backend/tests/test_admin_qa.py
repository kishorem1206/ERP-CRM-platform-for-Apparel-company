"""Admin QA fixes (pages 11–16).

Run one test at a time: python -m pytest tests/test_admin_qa.py::<test> -q
"""
import uuid
from decimal import Decimal

from sqlalchemy import text

from tests.test_reports_qa import _token
from tests.test_tenant_rls import API, _run

ADMIN = ["admin.settings", "admin.users", "admin.roles", "production.view", "production.create", "production.edit"]


def test_company_settings_are_checked_and_used():
    """Page 12: the same detail rules as the platform form; the state code follows the GSTIN; one
    company per GSTIN; fabric variance 0–20% becomes the default wastage; negative stock isn't changed."""
    async def check(c, conn, w):
        h = _token(w.b.user, w.b.company, ADMIN)
        put = lambda body: c.put(f"{API}/admin/company", headers=h, json=body)  # noqa: E731
        for body in ({"name": "Q" * 201}, {"gstin": "GST1800BGSJJ"}, {"pan": "ABC123"}, {"pincode": "60AB01"},
                     {"phone": "call me"}, {"email": "nope"}, {"fabric_variance_pct": -1}, {"fabric_variance_pct": 50},
                     {"gstin": "33AAAQA1234B1Z5", "state_code": 29}, {"name": ""}):
            r = await put(body)
            assert r.status_code == 422, (body, r.status_code, r.text[:200])
        tag = uuid.uuid4().hex[:5].upper()
        letters = "".join(chr(65 + int(ch, 16) % 26) for ch in tag)
        mine = f"33{letters}1234F1Z5"
        r = await put({"gstin": mine.lower()})
        assert r.status_code == 200 and r.json()["data"]["gstin"] == mine and r.json()["data"]["state_code"] == 33, r.text
        other = f"29{letters}1234F1Z5"
        await conn.execute(text("UPDATE companies SET gstin = :g WHERE id = :i"), {"g": other, "i": w.a_company})
        r = await put({"gstin": other})
        assert r.status_code == 409 and "already has GSTIN" in r.text, r.text
        r = await put({"negative_stock_allowed": True, "fabric_variance_pct": 5})
        assert r.status_code == 200 and r.json()["data"]["negative_stock_allowed"] is False, r.text

        # Fabric variance is the default wastage: on a new lot's stages and on its cost.
        style, proc = uuid.uuid4(), uuid.uuid4()
        await conn.execute(text("INSERT INTO styles (id, company_id, name, code) VALUES (:i, :c, :n, :k)"),
                           {"i": style, "c": w.b.company, "n": f"QA Var {tag}", "k": f"QV{tag}"})
        await conn.execute(text("INSERT INTO style_processes (id, style_id, seq, process_name) VALUES (:i, :s, 0, 'Cutting')"),
                           {"i": proc, "s": style})
        r = await c.post(f"{API}/production/lots", headers=h, json={"style_id": str(style), "planned_qty": 10})
        assert r.status_code in (200, 201), r.text
        lot = r.json()["data"]
        assert Decimal(str(lot["stages"][0]["tolerance_pct"])) == 5, lot["stages"][0]["tolerance_pct"]
        wastage = next(x for x in lot["cost_summary"]["components"] if x["name"].startswith("Wastage"))
        assert "5" in wastage["note"] and "company default" in wastage["note"], wastage
    _run(check, http=True)


def test_user_management_cannot_gain_access():
    """Page 13: roles can be given only by someone who holds their permissions; users can be managed only
    within your own access; the owner's roles never change here; nobody switches themselves off; new users
    get a temporary password; a Company Admin can issue a new temporary password and turn off 2FA."""
    from app.core.security import hash_password

    async def check(c, conn, w):
        co, tag = w.b.company, uuid.uuid4().hex[:6]

        async def role(name, codes):
            rid = uuid.uuid4()
            await conn.execute(text("INSERT INTO roles (id, company_id, name, is_system) VALUES (:i, :c, :n, false)"),
                               {"i": rid, "c": co, "n": f"{name} {tag}"})
            await conn.execute(text("INSERT INTO role_permissions (role_id, permission_id) SELECT :r, id FROM permissions "
                                    "WHERE (:all OR code = ANY(:codes))"), {"r": rid, "all": codes is None, "codes": codes or []})
            return rid

        async def person(name, role_id=None, owner=False):
            uid = uuid.uuid4()
            await conn.execute(text(
                "INSERT INTO users (id, company_id, email, hashed_password, is_active, is_owner, created_at, updated_at) "
                "VALUES (:i, :c, :e, :h, true, :o, now(), now())"),
                {"i": uid, "c": co, "e": f"qa-{name}-{tag}@apparel-erp-test.com", "h": hash_password("Start#Pass2026"), "o": owner})
            if role_id:
                await conn.execute(text("INSERT INTO user_roles (user_id, role_id) VALUES (:u, :r)"), {"u": uid, "r": role_id})
            return uid

        admin_role = await role("QA Admin", None)
        users_role = await role("QA Users", ["admin.users"])
        owner = await person("owner", admin_role, owner=True)
        uo = await person("usersonly", users_role)
        boss = await person("boss", admin_role)
        hu = _token(uo, co, ["admin.users"])
        ho = _token(owner, co, ["admin.users"])
        new = lambda h, **kw: c.post(f"{API}/admin/users", headers=h, json={  # noqa: E731
            "email": f"qa-new-{uuid.uuid4().hex[:8]}@apparel-erp-test.com", "password": "Start#Pass2026", **kw})

        for kw in ({"password": "1"}, {"full_name": "N" * 300}, {"phone": "call me"}, {"role_ids": [str(uuid.uuid4())]}):
            assert (await new(ho, **kw)).status_code in (404, 422), kw
        r = await new(hu, role_ids=[str(admin_role)])
        assert r.status_code == 403, r.text
        r = await new(hu, role_ids=[str(users_role)])
        assert r.status_code == 201, r.text
        plain = r.json()["data"]["id"]
        mc = (await conn.execute(text("SELECT must_change_password FROM users WHERE id = :i"), {"i": plain})).scalar()
        assert mc is True

        roles = lambda h, uid, ids: c.post(f"{API}/admin/users/{uid}/roles", headers=h, json={"role_ids": [str(i) for i in ids]})  # noqa: E731
        assert (await roles(hu, uo, [admin_role])).status_code == 403
        assert (await roles(hu, plain, [admin_role])).status_code == 403
        assert (await roles(ho, plain, [admin_role])).status_code == 200      # the owner may
        assert (await roles(ho, owner, [])).status_code == 403                 # the owner's roles never change here
        n = (await conn.execute(text("SELECT count(*) FROM user_roles WHERE user_id = :u"), {"u": owner})).scalar()
        assert n == 1

        patch = lambda h, uid, body: c.patch(f"{API}/admin/users/{uid}", headers=h, json=body)  # noqa: E731
        assert (await patch(hu, boss, {"is_active": False})).status_code == 403     # more access than theirs
        assert (await patch(hu, uo, {"is_active": False})).status_code == 403       # themselves
        assert (await c.post(f"{API}/admin/users/{owner}/temporary-password", headers=hu)).status_code == 403
        assert (await c.post(f"{API}/admin/users/{boss}/temporary-password", headers=hu)).status_code == 403

        # Helping a locked-out user (within your access)
        await conn.execute(text("UPDATE users SET failed_login_count = 5, locked_until = now() + interval '1 hour', "
                                "totp_enabled = true, totp_secret = 'JBSWY3DPEHPK3PXP', must_change_password = false WHERE id = :i"), {"i": plain})
        r = await c.post(f"{API}/admin/users/{plain}/temporary-password", headers=ho)
        assert r.status_code == 200 and len(r.json()["data"]["temporary_password"]) >= 10, r.text
        row = (await conn.execute(text("SELECT must_change_password, failed_login_count, locked_until FROM users WHERE id = :i"), {"i": plain})).one()
        assert tuple(row) == (True, 0, None), row
        r = await c.post(f"{API}/admin/users/{plain}/turn-off-2fa", headers=ho)
        assert r.status_code == 200
        tf = (await conn.execute(text("SELECT totp_enabled, totp_secret FROM users WHERE id = :i"), {"i": plain})).one()
        assert tuple(tf) == (False, None)
        assert (await c.post(f"{API}/admin/users/{owner}/turn-off-2fa", headers=ho)).status_code == 403   # yourself
    _run(check, http=True)


def test_roles_cannot_be_used_to_gain_access():
    """Pages 14–15: names are checked and unique ignoring case; a role in use isn't deleted; a user may put
    only permissions they hold on a role, and edit only roles within their own access; the owner may do anything."""
    from app.core.security import hash_password

    async def check(c, conn, w):
        co, tag = w.b.company, uuid.uuid4().hex[:6]

        async def role(name, codes):
            rid = uuid.uuid4()
            await conn.execute(text("INSERT INTO roles (id, company_id, name, is_system) VALUES (:i, :c, :n, false)"),
                               {"i": rid, "c": co, "n": f"{name} {tag}"})
            await conn.execute(text("INSERT INTO role_permissions (role_id, permission_id) SELECT :r, id FROM permissions "
                                    "WHERE (:all OR code = ANY(:codes))"), {"r": rid, "all": codes is None, "codes": codes or []})
            return rid

        async def person(name, role_id, owner=False):
            uid = uuid.uuid4()
            await conn.execute(text(
                "INSERT INTO users (id, company_id, email, hashed_password, is_active, is_owner, created_at, updated_at) "
                "VALUES (:i, :c, :e, :h, true, :o, now(), now())"),
                {"i": uid, "c": co, "e": f"qa-{name}-{tag}@apparel-erp-test.com", "h": hash_password("x" * 10), "o": owner})
            await conn.execute(text("INSERT INTO user_roles (user_id, role_id) VALUES (:u, :r)"), {"u": uid, "r": role_id})
            return uid

        perm = lambda code: conn.execute(text("SELECT id FROM permissions WHERE code = :c"), {"c": code})  # noqa: E731
        sales_view = str((await perm("sales.view")).scalar())
        finance_view = str((await perm("finance.view")).scalar())
        all_ids = [str(r[0]) for r in (await conn.execute(text("SELECT id FROM permissions"))).all()]
        admin_role = await role("QA Admin", None)
        ro_role = await role("QA Roles", ["admin.roles", "sales.view"])
        owner = await person("owner", admin_role, owner=True)
        ro = await person("rolesonly", ro_role)
        hr, ho = _token(ro, co, ["admin.roles"]), _token(owner, co, ["admin.roles"])

        for body in ({"name": "  "}, {"name": "R" * 101}):
            assert (await c.post(f"{API}/admin/roles", headers=ho, json=body)).status_code == 422, body
        r = await c.post(f"{API}/admin/roles", headers=ho, json={"name": f"QA Cutting {tag}"})
        assert r.status_code == 201, r.text
        cut = r.json()["data"]["id"]
        assert (await c.post(f"{API}/admin/roles", headers=ho, json={"name": f"qa cutting {tag}"})).status_code == 409
        assert (await c.patch(f"{API}/admin/roles/{cut}", headers=ho, json={"name": f"QA Roles {tag}"})).status_code == 409

        put = lambda h, rid, ids: c.put(f"{API}/admin/roles/{rid}/permissions", headers=h, json={"permission_ids": ids})  # noqa: E731
        assert (await put(hr, ro_role, all_ids)).status_code == 403            # their own role, everything
        assert (await put(hr, cut, [finance_view])).status_code == 403         # a permission they don't have
        assert (await put(hr, cut, [sales_view])).status_code == 200           # one they do have
        assert (await put(ho, cut, [sales_view, finance_view])).status_code == 200   # the owner may
        assert (await put(hr, cut, [sales_view])).status_code == 403           # the role now holds more than they do
        assert (await put(ho, cut, [str(uuid.uuid4())])).status_code == 422
        n = (await conn.execute(text("SELECT count(*) FROM role_permissions WHERE role_id = :r"), {"r": ro_role})).scalar()
        assert n == 2, "the roles-only admin's own role is unchanged"

        # In use → not deleted; once nobody has it, it can be.
        await person("holder", cut)
        r = await c.delete(f"{API}/admin/roles/{cut}", headers=ho)
        assert r.status_code == 409 and "user(s) have this role" in r.text, r.text
        await conn.execute(text("DELETE FROM user_roles WHERE role_id = :r"), {"r": cut})
        assert (await c.delete(f"{API}/admin/roles/{cut}", headers=ho)).status_code == 200
    _run(check, http=True)


def test_master_data_rules():
    """Page 16: long values and unreal values are a 4xx (never 500); unit abbreviations and warehouse
    codes are unique ignoring case; HSN codes are 2/4/6/8 digits with a real GST slab."""
    async def check(c, conn, w):
        h = _token(w.b.user, w.b.company, ["master_data.view", "master_data.create", "master_data.edit", "master_data.delete"])
        tag = uuid.uuid4().hex[:4]
        post = lambda ep, body: c.post(f"{API}/master/{ep}", headers=h, json=body)  # noqa: E731
        fresh_hsn = f"99{uuid.uuid4().int % 10**6:06d}"   # an 8-digit code nobody has, so only the rate decides
        assert (await conn.execute(text("SELECT count(*) FROM hsn_codes WHERE hsn = :h"), {"h": fresh_hsn})).scalar() == 0
        bad = [
            ("categories", {"name": "L" * 101}), ("brands", {"name": "L" * 101}), ("style-parts", {"name": "L" * 101}),
            ("sizes", {"name": "L" * 21}), ("sizes", {"name": "XS", "sort_order": -1}),
            ("colours", {"name": "L" * 101}), ("colours", {"name": f"QA {tag}", "hex_code": "red"}),
            ("units", {"name": "L" * 51, "abbreviation": "x"}), ("units", {"name": f"QA {tag}", "abbreviation": "q", "unit_type": "banana"}),
            ("processes", {"name": f"QA {tag}", "default_min_rate": 10, "default_max_rate": 2}),
            ("processes", {"name": f"QA {tag}", "default_tolerance_pct": 250}),
            ("processes", {"name": f"QA {tag}", "default_min_rate": -1}),
            ("processes", {"name": f"QA {tag}", "default_min_rate": 1, "default_max_rate": 2, "default_planned_rate": 5}),
            ("warehouses", {"name": "L" * 201}), ("warehouses", {"name": f"QA {tag}", "material_type": "gold"}),
            ("hsn", {"hsn": "abc"}), ("hsn", {"hsn": "123"}), ("hsn", {"hsn": fresh_hsn, "gst_rate": 7}),
            ("hsn", {"hsn": fresh_hsn, "gst_rate": -1}), ("hsn", {"hsn": fresh_hsn, "gst_rate": 5, "cess_rate": -1}),
        ]
        for ep, body in bad:
            r = await post(ep, body)
            assert 400 <= r.status_code < 500, (ep, body, r.status_code, r.text[:160])
        assert (await post("units", {"name": f"QA A {tag}", "abbreviation": f"q{tag}"})).status_code == 201
        r = await post("units", {"name": f"QA B {tag}", "abbreviation": f" Q{tag.upper()} "})
        assert r.status_code == 409, r.text
        assert (await post("warehouses", {"name": f"QA W1 {tag}", "code": f"WH{tag}"})).status_code == 201
        r = await post("warehouses", {"name": f"QA W2 {tag}", "code": f"wh{tag}"})
        assert r.status_code == 409, r.text
        r = await post("colours", {"name": f"QA C {tag}", "hex_code": "#1a2B3c"})
        assert r.status_code == 201, r.text
        r = await post("processes", {"name": f"QA P {tag}", "default_min_rate": 1, "default_max_rate": 3, "default_planned_rate": 2, "default_tolerance_pct": 5})
        assert r.status_code == 201, r.text
    _run(check, http=True)
