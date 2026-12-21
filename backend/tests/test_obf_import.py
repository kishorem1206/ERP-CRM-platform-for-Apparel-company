"""Order Booking Form, phase 4: importing the buyer's order.

A CSV or .xlsx is read wherever its table starts; each row is matched to an
SKU by SKU, or by product + colour + size; rows that can't be matched come
back with the reason; the buyer's PO number and date are picked up from
labelled cells; rates come from the order's price list. Nothing is saved.
The buyer's file can be attached to the order form.

Run: python -m pytest tests/test_obf_import.py -q
"""
import io
import uuid
import zipfile
from datetime import datetime
from decimal import Decimal

from sqlalchemy import text

from tests.test_tenant_rls import API, _run

D = Decimal


async def _setup(conn, company, tag, num):
    unit = (await conn.execute(text(
        "SELECT id FROM units WHERE company_id = :c OR company_id IS NULL LIMIT 1"), {"c": company})).scalar()
    ids = {}

    async def ins(table, ref, **cols):
        ids[ref] = uuid.uuid4()
        keys = ", ".join(cols)
        vals = ", ".join(f":{k}" for k in cols)
        await conn.execute(text(f"INSERT INTO {table} (id, company_id, {keys}) VALUES (:id, :co, {vals})"),
                           {"id": ids[ref], "co": company, **cols})
    await ins("colours", "red", name=f"Red{tag}")
    await ins("colours", "blue", name=f"Blue{tag}")
    await ins("sizes", "m", name=f"M{tag}", sort_order=2)
    await ins("sizes", "s", name=f"S{tag}", sort_order=1)
    await ins("products", "tee", code=f"IMPT{tag}", name=f"Imp Tee {tag}", product_type="finished_good", unit_id=unit)
    await ins("products", "bag", code=f"IMPB{tag}", name=f"Imp Bag {tag}", product_type="finished_good", unit_id=unit,
              wholesale_price=40)
    await ins("products", "tw1", code=f"TW1{tag}", name=f"Twin {tag}", product_type="finished_good", unit_id=unit)
    await ins("products", "tw2", code=f"TW2{tag}", name=f"Twin {tag}", product_type="finished_good", unit_id=unit)
    for ref, sku, colour, size, active in (("RS", f"IMP-RS-{tag}", "red", "s", True), ("RM", f"IMP-RM-{tag}", "red", "m", True),
                                           ("BS", num, "blue", "s", True), ("OFF", f"IMP-OFF-{tag}", "blue", "m", False)):
        ids[ref] = uuid.uuid4()
        await conn.execute(text(
            "INSERT INTO product_variants (id, product_id, sku, colour_id, size_id, is_active) VALUES (:i, :p, :s, :c, :z, :a)"),
            {"i": ids[ref], "p": ids["tee"], "s": sku, "c": ids[colour], "z": ids[size], "a": active})
    return ids, unit


def _csv(tag):
    rows = [
        "Buyer Purchase Order,,,,,,",
        "PO No:,BPO-77,,,,,",
        "Date,16/12/2026,,,,,",
        ",,,,,,",
        "Sl,SKU,Style,Colour,Size,Qty,Rate",
        f"1,IMP-RS-{tag},,,,24,",                      # 6  SKU
        f"2,,Imp Tee {tag},red{tag},M{tag},12,99.50",  # 7  product + colour + size, buyer's rate
        f"3,,IMPB{tag},,,5,",                          # 8  product code, no variants
        f"4,NOPE-{tag},,,,3,",                         # 9  unknown SKU
        f"5,,Imp Tee {tag},Green,S{tag},2,",           # 10 no such colour
        f"6,,Imp Tee {tag},,,4,",                      # 11 colour and size needed
        f"7,IMP-RS-{tag},,,,abc,",                     # 12 bad qty
        f"8,IMP-RS-{tag},,,,0,",                       # 13 zero qty
        f"9,IMP-RS-{tag},,,,2,x",                      # 14 bad rate
        f"10,,Twin {tag},,,1,",                        # 15 two products
        f"11,IMP-OFF-{tag},,,,1,",                     # 16 switched off
        ",,,,,,",                                      # 17 blank: skipped
        "Total,,,,,,49,",                              # 18 totals: skipped
        f"12,,IMPB{tag},Red,,1,",                      # 19 no colours on the bag
        f"13,,,,,1,",                                  # 20 nothing to match
    ]
    return ("\r\n".join(rows) + "\r\n").encode()


def test_buyer_order_import():
    async def check(c, conn, w):
        tag = uuid.uuid4().hex[:5].upper()
        num = "88" + str(uuid.uuid4().int)[:8]   # an all-digit SKU, which Excel stores as a number
        ids, unit = await _setup(conn, w.b.company, tag, num)
        r = await c.post(f"{API}/sales/price-lists", json={"name": f"QA imp {tag}"}, headers=w.B)
        lst = r.json()["data"]["id"]
        await c.post(f"{API}/sales/price-lists/{lst}/items", json={"product_id": str(ids["tee"]), "unit_price": 100}, headers=w.B)
        cust = (await c.post(f"{API}/sales/customers", json={"code": f"I{tag}", "legal_name": f"QA Imp {tag}", "price_list_id": lst},
                             headers=w.B)).json()["data"]["id"]
        url = f"{API}/sales/orders/import-preview"

        def up(data, name="po.csv", headers=w.B, **form):
            return c.post(url, files={"file": (name, data, "text/csv")}, data={"customer_id": cust, **form}, headers=headers)

        r = await up(_csv(tag))
        assert r.status_code == 200, r.text
        d = r.json()["data"]
        assert d["po_number"] == "BPO-77" and d["po_date"] == "2026-12-16" and d["po_taken"] is False
        got = [(l["row"], l["sku"], D(l["quantity"]), D(l["rate"]), l["file_rate"] and D(l["file_rate"])) for l in d["lines"]]
        assert got == [(6, f"IMP-RS-{tag}", 24, 100, None), (7, f"IMP-RM-{tag}", 12, 100, D("99.50")),
                       (8, f"IMPB{tag}", 5, 40, None)], got
        assert d["lines"][2]["variant_id"] is None and d["lines"][2]["rate_source"] == "wholesale"
        reasons = {u["row"]: u["reason"] for u in d["unmatched"]}
        assert reasons == {
            9: f"No SKU called NOPE-{tag}",
            10: f"Imp Tee {tag} has no Green / S{tag} SKU",
            11: f"Imp Tee {tag} comes in more than one; give the colour and size",
            12: 'Qty "abc" isn\'t a number',
            13: "Qty must be more than 0",
            14: 'Rate "x" isn\'t a number',
            15: f"2 products are called Twin {tag}; give the SKU",
            16: f"SKU IMP-OFF-{tag} is switched off",
            19: f"Imp Bag {tag} has no colours or sizes",
            20: "No SKU or product given",
        }, reasons
        assert d["rows_read"] == 13 and D(d["total_qty"]) == 41

        # Excel: numbers and dates in cells, the SKU column by another name.
        from openpyxl import Workbook
        wb = Workbook()
        ws = wb.active
        ws.append(["PO Number", 4711])
        ws.append(["PO Date", datetime(2026, 12, 15)])
        ws.append([])
        ws.append(["SKU Code", "Qty", "Price"])
        ws.append([int(num), 6.0, None])
        ws.append([f"IMP-RS-{tag}", 2.5, 120])
        buf = io.BytesIO()
        wb.save(buf)
        # Some exporters write whole numbers as "880.0": make the SKU cell read back as a float.
        src, fixed = zipfile.ZipFile(io.BytesIO(buf.getvalue())), io.BytesIO()
        with zipfile.ZipFile(fixed, "w", zipfile.ZIP_DEFLATED) as z:
            for item in src.infolist():
                body = src.read(item.filename)
                if item.filename == "xl/worksheets/sheet1.xml":
                    body = body.replace(f"<v>{num}</v>".encode(), f"<v>{num}.0</v>".encode())
                    assert f"{num}.0".encode() in body
                z.writestr(item, body)
        r = await up(fixed.getvalue(), name="Buyer PO.xlsx")
        assert r.status_code == 200, r.text
        d = r.json()["data"]
        assert d["po_number"] == "4711" and d["po_date"] == "2026-12-15"
        assert [(l["sku"], D(l["quantity"]), l["file_rate"] and D(l["file_rate"])) for l in d["lines"]] == [
            (num, 6, None), (f"IMP-RS-{tag}", D("2.5"), D("120.00"))], d["lines"]

        # The list given wins over the customer's.
        r2 = await c.post(f"{API}/sales/price-lists", json={"name": f"QA imp2 {tag}"}, headers=w.B)
        lst2 = r2.json()["data"]["id"]
        await c.post(f"{API}/sales/price-lists/{lst2}/items", json={"product_id": str(ids["tee"]), "unit_price": 77}, headers=w.B)
        d = (await up(_csv(tag), price_list_id=lst2)).json()["data"]
        assert D(d["lines"][0]["rate"]) == 77

        # Files it can't read are refused with the reason.
        for data, name, code in ((b"a,b\r\n1,2\r\n", "x.csv", "NO_HEADINGS"), (b"x", "x.xls", "BAD_FILE_TYPE"),
                                 (b"\x89PNG....", "x.png", "BAD_FILE_TYPE"), (b"not a zip", "x.xlsx", "BAD_FILE"),
                                 (b"PK\x03\x04garbage", "x.xlsx", "BAD_FILE"), (b"a\x00b", "x.csv", "BAD_FILE"),
                                 (b"SKU,Qty\r\n" + b"X,1\r\n" * 2001, "x.csv", "TOO_MANY_ROWS"),
                                 (b"SKU,Qty\r\n" + b"X" * (5 * 1024 * 1024), "x.csv", "FILE_TOO_BIG")):
            r = await up(data, name=name)
            assert r.status_code == 422 and r.json()["error"]["code"] == code, (name, code, r.text[:200])

        # A PO number already booked for the customer is flagged.
        body = {"customer_id": cust, "order_date": "2026-12-16", "customer_po_number": "BPO-77",
                "items": [{"product_id": str(ids["tee"]), "variant_id": str(ids["RS"]), "unit_id": str(unit),
                           "quantity": 1, "unit_price": 100}]}
        r = await c.post(f"{API}/sales/orders", json=body, headers=w.B)
        assert r.status_code == 201, r.text
        so = r.json()["data"]["id"]
        assert (await up(_csv(tag))).json()["data"]["po_taken"] is True

        # The buyer's file can be attached to the order form, and listed.
        r = await c.post(f"{API}/attachments/upload", files={"file": ("po.csv", _csv(tag), "text/csv")},
                         data={"entity_type": "sales_order", "entity_id": so}, headers=w.B)
        assert r.status_code == 200, r.text
        r = await c.get(f"{API}/attachments", params={"entity_type": "sales_order", "entity_id": so}, headers=w.B)
        assert [a["file_name"] for a in r.json()["data"]] == ["po.csv"]

        # Another company: B's customer, list and order are not found; B's SKUs don't match.
        assert (await up(_csv(tag), headers=w.A)).status_code == 404
        r = await c.post(url, files={"file": ("po.csv", _csv(tag), "text/csv")}, data={"price_list_id": lst}, headers=w.A)
        assert r.status_code == 404
        r = await c.post(url, files={"file": ("po.csv", _csv(tag), "text/csv")}, headers=w.A)
        assert r.status_code == 200 and r.json()["data"]["lines"] == [], r.text
        r = await c.post(f"{API}/attachments/upload", files={"file": ("po.csv", b"x", "text/csv")},
                         data={"entity_type": "sales_order", "entity_id": so}, headers=w.A)
        assert r.status_code == 404
        # The template reads back with no problems.
        r = await c.get(f"{API}/sales/orders/import-template", headers=w.B)
        assert r.status_code == 200 and r.text.startswith("PO No,")
    _run(check, http=True)
