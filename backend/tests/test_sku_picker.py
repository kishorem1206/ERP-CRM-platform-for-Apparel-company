"""Order Booking Form, phase 2: the SKU picker ("Select products").

Filters by product / SKU, brand, category, sub-category, colours and sizes,
with each filter's choices narrowed by the others; rows carry the rate from
the order's price list (the same answer as /price-lists/resolve, price breaks
included), stock, what open orders hold, pieces per box, HSN and GST.

Run: python -m pytest tests/test_sku_picker.py -q
"""
import uuid
from decimal import Decimal

from sqlalchemy import text

from tests.test_tenant_rls import API, _run


def test_sku_picker_filters_rates_and_stock():
    async def check(c, conn, w):
        tag = uuid.uuid4().hex[:6]
        co = w.b.company
        ids = {}

        async def row(table, ref, **cols):
            i = uuid.uuid4()
            ids[ref] = i
            names = ", ".join(["id", "company_id", *cols])
            vals = ", ".join([":id", ":c", *[f":{k}" for k in cols]])
            await conn.execute(text(f"INSERT INTO {table} ({names}) VALUES ({vals})"), {"id": i, "c": co, **cols})
            return i

        await row("brands", "brand1", name=f"Brand One {tag}")
        await row("brands", "brand2", name=f"Brand Two {tag}")
        await row("categories", "cat", name=f"Tees {tag}")
        await row("sub_categories", "sub", name=f"Round neck {tag}", category_id=ids["cat"])
        await row("colours", "red", name=f"Red {tag}")
        await row("colours", "blue", name=f"Blue {tag}")
        await row("sizes", "s", name=f"S{tag}"[:20], sort_order=1)
        await row("sizes", "m", name=f"M{tag}"[:20], sort_order=2)
        hsn_id, hsn, gst = (await conn.execute(text("SELECT id, hsn, gst_rate FROM hsn_codes ORDER BY hsn LIMIT 1"))).first()
        unit = w.b.kg

        async def product(ref, code, **cols):
            pid = await row("products", ref, code=code, name=f"QA Pick {ref} {tag}", product_type="finished_good",
                            unit_id=unit, is_active=True, **cols)
            await conn.execute(text("UPDATE products SET created_at = now(), updated_at = now() WHERE id = :i"), {"i": pid})
            return pid
        p1 = await product("Alpha", f"PA{tag}", brand_id=ids["brand1"], category_id=ids["cat"],
                           sub_category_id=ids["sub"], hsn_id=hsn_id)
        p2 = await product("Beta", f"PB{tag}", brand_id=ids["brand2"], wholesale_price=55)
        p3 = await product("Gamma", f"PG{tag}")

        async def variant(name, pid, colour, size, active=True):
            vid = uuid.uuid4()
            ids[name] = vid
            await conn.execute(text(
                "INSERT INTO product_variants (id, product_id, sku, colour_id, size_id, is_active) VALUES (:i, :p, :s, :c, :z, :a)"),
                {"i": vid, "p": pid, "s": f"{name}-{tag}", "c": ids.get(colour), "z": ids.get(size), "a": active})
            return vid
        red_s = await variant("RS", p1, "red", "s")
        red_m = await variant("RM", p1, "red", "m")
        blue_s = await variant("BS", p1, "blue", "s")
        await variant("BM", p1, "blue", "m", active=False)
        await variant("GX", p3, "red", "s", active=False)       # Gamma: only a switched-off SKU
        await conn.execute(text("UPDATE styles SET product_id = :p, pieces_per_box = 6 WHERE id = :s"), {"p": p1, "s": w.style})

        # 30 of Red-S in stock.
        await conn.execute(text(
            "INSERT INTO inventory_transactions (company_id, transaction_type, material_type, product_id, variant_id, warehouse_id, "
            "quantity, unit_id, direction, transaction_date, created_by) "
            "VALUES (:c, 'receipt', 'finished_good', :p, :v, :w, 30, :u, 1, CURRENT_DATE, :by)"),
            {"c": co, "p": p1, "v": red_s, "w": w.b.wh, "u": unit, "by": w.b.user})

        # A customer on a wholesale list: product 100, Red-M 120, 50+ at 90; Blue-S 80 for this customer only.
        r = await c.post(f"{API}/sales/customers", json={"code": f"K{tag}", "legal_name": f"QA Pick Buyer {tag}"}, headers=w.B)
        cust = r.json()["data"]["id"]
        lists = []
        for n in ("W", "X"):
            r = await c.post(f"{API}/sales/price-lists", json={"name": f"QA Pick {n} {tag}"}, headers=w.B)
            lists.append(r.json()["data"]["id"])
        for item in ({"product_id": str(p1), "unit_price": 100}, {"product_id": str(p1), "variant_id": str(red_m), "unit_price": 120},
                     {"product_id": str(p1), "unit_price": 90, "min_quantity": 50},
                     {"product_id": str(p1), "variant_id": str(blue_s), "unit_price": 80, "customer_id": cust}):
            r = await c.post(f"{API}/sales/price-lists/{lists[0]}/items", json=item, headers=w.B)
            assert r.status_code == 201, r.text
        await c.post(f"{API}/sales/price-lists/{lists[1]}/items", json={"product_id": str(p1), "unit_price": 70}, headers=w.B)
        await conn.execute(text("UPDATE customers SET price_list_id = :l WHERE id = :c"), {"l": lists[0], "c": cust})

        # An open order form holds 10 of Red-S.
        r = await c.post(f"{API}/sales/orders", json={
            "customer_id": cust, "order_date": "2026-12-16", "customer_po_number": f"HOLD-{tag}",
            "items": [{"product_id": str(p1), "variant_id": str(red_s), "unit_id": str(unit), "quantity": 10, "unit_price": 100}]},
            headers=w.B)
        assert r.status_code == 201, r.text

        url = f"{API}/sales/sku-picker"

        async def pick(**f):
            r = await c.post(url, json={"search": tag, "customer_id": cust, **f}, headers=w.B)
            assert r.status_code == 200, r.text
            return r.json()["data"]
        skus = lambda d: [x["sku"] for x in d["rows"]]
        names = lambda d, k: sorted(x["name"] for x in d["facets"][k])

        # Every active SKU; a product without variants is one row; switched-off SKUs and Gamma left out.
        d = await pick()
        assert skus(d) == [f"BS-{tag}", f"RS-{tag}", f"RM-{tag}", f"PB{tag}"], skus(d)
        assert d["total"] == 4 and d["truncated"] is False
        assert names(d, "brands") == [f"Brand One {tag}", f"Brand Two {tag}"]
        assert names(d, "colours") == [f"Blue {tag}", f"Red {tag}"]
        assert [x["name"] for x in d["facets"]["sizes"]] == [f"S{tag}", f"M{tag}"]    # size order
        rows = {x["sku"]: x for x in d["rows"]}

        # Rates: SKU's own price, the customer's own price, the product's, the master's wholesale price.
        assert Decimal(rows[f"RS-{tag}"]["rate"]) == 100 and rows[f"RS-{tag}"]["rate_source"] == "price_list"
        assert Decimal(rows[f"RM-{tag}"]["rate"]) == 120
        assert Decimal(rows[f"BS-{tag}"]["rate"]) == 80 and rows[f"BS-{tag}"]["rate_source"] == "customer_price_list"
        assert Decimal(rows[f"PB{tag}"]["rate"]) == 55 and rows[f"PB{tag}"]["rate_source"] == "wholesale"
        # Stock less what open orders hold; pieces per box from the style; HSN and GST from the master.
        rs = rows[f"RS-{tag}"]
        assert (Decimal(rs["stock"]), Decimal(rs["committed"]), Decimal(rs["free"])) == (30, 10, 20)
        assert rs["pieces_per_box"] == 6 and rows[f"PB{tag}"]["pieces_per_box"] is None
        assert rs["hsn_code"] == hsn and Decimal(rs["gst_rate"]) == Decimal(gst)
        # Another list given: its rates.
        d = await pick(price_list_id=lists[1])
        assert Decimal({x["sku"]: x for x in d["rows"]}[f"RS-{tag}"]["rate"]) == 70

        # Filters, each narrowing the others' choices.
        d = await pick(brand_id=str(ids["brand1"]))
        assert skus(d) == [f"BS-{tag}", f"RS-{tag}", f"RM-{tag}"] and len(d["facets"]["brands"]) == 2
        d = await pick(category_id=str(ids["cat"]))
        assert f"PB{tag}" not in skus(d) and len(skus(d)) == 3
        d = await pick(sub_category_id=str(ids["sub"]))
        assert len(skus(d)) == 3
        d = await pick(colour_ids=[str(ids["blue"])])
        assert skus(d) == [f"BS-{tag}"] and [x["name"] for x in d["facets"]["sizes"]] == [f"S{tag}"]
        assert names(d, "colours") == [f"Blue {tag}", f"Red {tag}"]     # its own choices aren't narrowed
        d = await pick(size_ids=[str(ids["m"])])
        assert skus(d) == [f"RM-{tag}"] and names(d, "colours") == [f"Red {tag}"]
        d = await pick(colour_ids=[str(ids["red"]), str(ids["blue"])], size_ids=[str(ids["s"])])
        assert skus(d) == [f"BS-{tag}", f"RS-{tag}"]
        d = await pick(search=f"RM-{tag}")
        assert skus(d) == [f"RM-{tag}"]
        assert (await pick(search="%"))["rows"] == []

        # Rates for the chosen quantities: price breaks apply; the same answer as resolve.
        lines = [{"product_id": str(p1), "variant_id": str(red_s), "quantity": 60},
                 {"product_id": str(p1), "variant_id": str(red_s), "quantity": 10},
                 {"product_id": str(p1), "variant_id": str(red_m), "quantity": 60},
                 {"product_id": str(p1), "variant_id": str(blue_s), "quantity": 5},
                 {"product_id": str(p2), "quantity": 3}]
        r = await c.post(f"{url}/rates", json={"customer_id": cust, "lines": lines}, headers=w.B)
        assert r.status_code == 200, r.text
        got = [Decimal(x["unit_price"]) for x in r.json()["data"]]
        assert got == [90, 100, 120, 80, 55], got
        for ln, rate in zip(lines, got):
            res = (await c.get(f"{API}/sales/price-lists/resolve", params={
                "product_id": ln["product_id"], "customer_id": cust, "quantity": ln["quantity"],
                **({"variant_id": ln["variant_id"]} if "variant_id" in ln else {})}, headers=w.B)).json()["data"]
            assert Decimal(res["unit_price"]) == rate, (ln, res)

        # Limits.
        for bad in ({"search": "x" * 101}, {"colour_ids": [str(uuid.uuid4())] * 201}, {"size_ids": ["not-a-uuid"]}):
            assert (await c.post(url, json=bad, headers=w.B)).status_code == 422, bad
        for bad in ({"lines": []}, {"lines": [{"product_id": str(p1), "quantity": 0}]}):
            assert (await c.post(f"{url}/rates", json=bad, headers=w.B)).status_code == 422, bad

        # Another company sees none of it, and can't name these records.
        r = await c.post(url, json={"search": tag}, headers=w.A)
        assert r.status_code == 200 and r.json()["data"]["rows"] == []
        assert (await c.post(url, json={"brand_id": str(ids["brand1"])}, headers=w.A)).status_code == 404
        assert (await c.post(url, json={"colour_ids": [str(ids["red"])]}, headers=w.A)).status_code == 404
        assert (await c.post(f"{url}/rates", json={"lines": [{"product_id": str(p1), "quantity": 1}]}, headers=w.A)).status_code == 404
    _run(check, http=True)
