"""Style list QA fix D-079: each style carries the finished item it makes.

Run: python -m pytest tests/test_styles_list_qa.py -q
"""
from sqlalchemy import text

from tests.test_tenant_rls import API, _run


def test_style_list_names_its_finished_item():
    async def check(c, conn, w):
        await conn.execute(text("UPDATE styles SET product_id = :p WHERE id = :s"), {"p": w.b.fabric, "s": w.style})
        name, code = (await conn.execute(text("SELECT name, code FROM products WHERE id = :p"), {"p": w.b.fabric})).one()
        rows = (await c.get(f"{API}/production/styles", headers=w.B)).json()["data"]
        mine = next(r for r in rows if r["id"] == str(w.style))
        assert (mine["product_name"], mine["product_code"]) == (name, code)
        assert all(r["product_name"] is None for r in rows if r["product_id"] is None)
        # Company A sees none of B's styles.
        assert not any(r["id"] == str(w.style) for r in (await c.get(f"{API}/production/styles", headers=w.A)).json()["data"])
    _run(check, http=True)
