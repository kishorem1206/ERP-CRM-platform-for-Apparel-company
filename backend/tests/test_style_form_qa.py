"""Style form QA fixes D-080..D-085: what a style may be saved with.

Run: python -m pytest tests/test_style_form_qa.py -q
"""
import uuid

from sqlalchemy import text

from tests.test_tenant_rls import API, _run


def test_style_save_rules():
    async def check(c, conn, w):
        tag = uuid.uuid4().hex[:6].upper()
        url = f"{API}/production/styles"
        size = (await conn.execute(text("SELECT id FROM sizes WHERE company_id = :c LIMIT 1"), {"c": w.b.company})).scalar()

        async def post(body):
            return await c.post(url, json=body, headers=w.B)

        # Bad values are refused, not stored (D-083).
        for body in (
            {"name": "   "},
            {"name": f"Neg {tag}", "target_price": -5},
            {"name": f"Neg {tag}", "pieces_per_box": 0},
            {"name": f"Neg {tag}", "fabric_source": "banana"},
            {"name": f"Neg {tag}", "final_output_unit": "Barrels"},
            {"name": f"Neg {tag}", "code": "C" * 51},
            {"name": f"Neg {tag}", "trims": [{"trim_name": "Elastic", "quantity": -1}]},
            {"name": f"Neg {tag}", "fabrics": [{"fabric_name": "Jersey", "consumption": -0.5}]},
            {"name": f"Neg {tag}", "processes": [{"process_name": "Stitching", "tolerance_pct": 120}]},
        ):
            r = await post(body)
            assert r.status_code == 422, (body, r.status_code)

        # Output unit is matched whatever its case; a size given twice is one size (D-084).
        r = await post({"name": f"QA Style {tag}", "code": f"QA-{tag}", "final_output_unit": "pieces",
                        "sizes": [{"size_id": str(size)}, {"size_id": str(size), "sort_order": 1}]})
        assert r.status_code == 201, r.text
        first = r.json()["data"]
        assert first["final_output_unit"] == "Pieces"
        assert len(first["sizes"]) == 1

        # A second style can't take the same code or name (D-082).
        r = await post({"name": f"Other {tag}", "code": f"qa-{tag}".lower()})
        assert r.status_code == 422 and r.json()["error"]["code"] == "DUPLICATE_STYLE_CODE"
        r = await post({"name": f"  qa style {tag.lower()} "})
        assert r.status_code == 422 and r.json()["error"]["code"] == "DUPLICATE_STYLE"
        # ...nor be linked to the first style's product.
        r = await post({"name": f"Other {tag}", "product_id": first["product_id"]})
        assert r.status_code == 422 and r.json()["error"]["code"] == "product_in_use"

        # A finished item with the code and no style yet is still linked, not duplicated.
        pid = (await conn.execute(text(
            "INSERT INTO products (id, company_id, code, name, product_type, is_active, created_at)"
            " VALUES (gen_random_uuid(), :c, :code, :n, 'finished_good', true, now()) RETURNING id"),
            {"c": w.b.company, "code": f"FG-{tag}", "n": f"FG {tag}"})).scalar()
        r = await post({"name": f"FG style {tag}", "code": f"FG-{tag}"})
        assert r.status_code == 201 and r.json()["data"]["product_id"] == str(pid)

        # Saving a style with its own name and code is fine.
        r = await c.patch(f"{url}/{first['id']}", json={"name": f"QA Style {tag}", "code": f"QA-{tag}"}, headers=w.B)
        assert r.status_code == 200, r.text

        # Copies get names of their own.
        names = []
        for _ in range(2):
            r = await c.post(f"{url}/{first['id']}/clone", headers=w.B)
            assert r.status_code == 201, r.text
            names.append(r.json()["data"]["name"])
        assert names == [f"QA Style {tag} (Copy)", f"QA Style {tag} (Copy 2)"]
    _run(check, http=True)
