"""Import a buyer's order (CSV or Excel) into an order form.

The file's table is found by its headings (a Qty column and an SKU or Product
column, under any of the usual names), wherever it starts. Each row is matched
to one of the company's SKUs by its SKU, or by product (name or code) plus
colour and size. Rows that can't be matched come back with the reason, so
nothing is dropped without saying. The buyer's PO number and date are picked
up from labelled cells above the table when present. Rates come from the
order's price list (as on the form); a rate in the file is returned beside it.

Nothing is saved: the form is filled from the result and saved through the
usual checks.
"""
import csv
import io
import re
import zipfile
from datetime import date, datetime
from decimal import Decimal, InvalidOperation
from uuid import UUID

from sqlalchemy.ext.asyncio import AsyncSession

from app.domain.business_rules import BusinessRulesError
from app.services.pricing import PricingService
from app.services.sku_picker import pieces_per_box, sku_rows

MAX_BYTES = 5 * 1024 * 1024
MAX_UNZIPPED = 50 * 1024 * 1024
MAX_ROWS = 2000
HEADER_SCAN = 30

TEMPLATE = (
    "PO No,BPO-1001\r\nPO Date,16-12-2026\r\n\r\n"
    "SKU,Product,Colour,Size,Qty,Rate\r\n"
    "TS-RED-M,,,,24,\r\n"
    ",Classic Tee,Red,L,12,\r\n"
)


def _norm(v) -> str:
    return re.sub(r"[^a-z0-9#]+", " ", str(v).lower()).strip()


COLUMNS = {
    "sku": {"sku", "sku code", "sku no", "item code", "barcode", "ean", "article code"},
    "product": {"product", "product name", "product code", "item", "item name", "style", "style name", "style no",
                "style code", "description", "particulars", "article", "article no", "code"},
    "colour": {"colour", "color", "shade", "colour name", "color name"},
    "size": {"size", "size name"},
    "qty": {"qty", "quantity", "pcs", "pieces", "order qty", "ordered qty", "qty pcs", "no of pcs", "quantity pcs",
            "total qty"},
    "rate": {"rate", "price", "unit price", "rate per pc", "rate pc", "price per pc", "unit rate", "rate rs"},
}
PO_LABELS = {"po", "po no", "po number", "po #", "po ref", "buyer po", "buyer po no", "purchase order",
             "purchase order no", "purchase order number", "order no", "order number", "order ref"}
DATE_LABELS = {"date", "po date", "order date", "dated", "purchase order date"}
DATE_FORMATS = ("%d-%m-%Y", "%d/%m/%Y", "%d.%m.%Y", "%Y-%m-%d", "%d-%b-%Y", "%d %b %Y", "%d-%B-%Y", "%d %B %Y",
                "%d-%m-%y", "%d/%m/%y", "%d-%b-%y")


def _cell(v) -> str:
    """A cell as text: whole numbers from Excel lose their '.0'."""
    if v is None:
        return ""
    if isinstance(v, float) and v.is_integer():
        return str(int(v))
    if isinstance(v, datetime):
        return v.date().isoformat()
    return str(v).strip()


def _to_date(v) -> date | None:
    if isinstance(v, datetime):
        return v.date()
    if isinstance(v, date):
        return v
    text = _cell(v)
    for fmt in DATE_FORMATS:
        try:
            return datetime.strptime(text, fmt).date()
        except ValueError:
            continue
    return None


def read_table(data: bytes, filename: str) -> list[list]:
    """The first sheet of an .xlsx, or a CSV, as rows of cells."""
    name = (filename or "").lower()
    if len(data) > MAX_BYTES:
        raise BusinessRulesError("FILE_TOO_BIG", "The file is over 5 MB. Split the order into smaller files.")
    if name.endswith(".xls"):
        raise BusinessRulesError("BAD_FILE_TYPE", "Old Excel (.xls) files can't be read. Save it as .xlsx or .csv.")
    if name.endswith(".xlsx"):
        if not data.startswith(b"PK\x03\x04"):
            raise BusinessRulesError("BAD_FILE", "This doesn't look like an Excel (.xlsx) file.")
        try:
            with zipfile.ZipFile(io.BytesIO(data)) as z:
                if sum(i.file_size for i in z.infolist()) > MAX_UNZIPPED:
                    raise BusinessRulesError("FILE_TOO_BIG", "The workbook is too large once opened.")
            from openpyxl import load_workbook
            wb = load_workbook(io.BytesIO(data), read_only=True, data_only=True)
            ws = wb.worksheets[0]
            rows = []
            for r in ws.iter_rows(values_only=True):
                rows.append(list(r))
                if len(rows) > MAX_ROWS + HEADER_SCAN + 1:
                    break
            wb.close()
            return rows
        except BusinessRulesError:
            raise
        except Exception:
            raise BusinessRulesError("BAD_FILE", "The Excel file couldn't be read. Check it opens, or save it as .csv.")
    if name.endswith(".csv") or name.endswith(".txt"):
        if b"\x00" in data[:4096]:
            raise BusinessRulesError("BAD_FILE", "This doesn't look like a CSV text file.")
        try:
            text = data.decode("utf-8-sig")
        except UnicodeDecodeError:
            text = data.decode("cp1252", errors="replace")
        sample = text[:4096]
        try:
            dialect = csv.Sniffer().sniff(sample, delimiters=",;\t|")
        except csv.Error:
            dialect = csv.excel
        return [row for _, row in zip(range(MAX_ROWS + HEADER_SCAN + 2), csv.reader(io.StringIO(text), dialect))]
    raise BusinessRulesError("BAD_FILE_TYPE", "Upload the buyer's order as an Excel (.xlsx) or CSV file.")


def find_header(rows: list[list]) -> tuple[int, dict]:
    """The heading row's index and which column holds what."""
    for i, row in enumerate(rows[:HEADER_SCAN]):
        cols: dict[str, int] = {}
        for j, v in enumerate(row):
            label = _norm(_cell(v))
            for key, names in COLUMNS.items():
                if label in names and key not in cols:
                    cols[key] = j
                    break
        if "qty" in cols and ("sku" in cols or "product" in cols):
            return i, cols
    raise BusinessRulesError(
        "NO_HEADINGS",
        "Couldn't find the column headings. The file needs a Qty column and an SKU or Product column "
        "(download the template to see the layout).")


def find_meta(rows: list[list], upto: int) -> tuple[str | None, date | None]:
    """The buyer's PO number and date from labelled cells above the table
    ("PO No | 1234" or "PO No: 1234")."""
    po = when = None
    for row in rows[:upto]:
        cells = [c for c in row]
        for j, v in enumerate(cells):
            text = _cell(v)
            if not text:
                continue
            label, _, inline = text.partition(":")
            key = _norm(label)
            value = inline.strip() if inline.strip() else next((c for c in cells[j + 1:] if _cell(c)), None)
            if value is None or value == "":
                continue
            if key in PO_LABELS and po is None:
                po = _cell(value)[:100] or None
            elif key in DATE_LABELS and when is None:
                when = _to_date(value)
    return po, when


def _number(text: str) -> Decimal | None:
    try:
        n = Decimal(text.replace(",", "").strip())
    except (InvalidOperation, ValueError):
        return None
    return n if n.is_finite() else None


async def preview(
    db: AsyncSession, company_id: UUID, data: bytes, filename: str, *,
    customer_id: UUID | None, price_list_id: UUID | None, on_date: date,
) -> dict:
    rows = read_table(data, filename)
    head, cols = find_header(rows)
    po, po_date = find_meta(rows, head)

    skus = await sku_rows(db, company_id, include_inactive=True)
    by_sku: dict[str, list[dict]] = {}
    by_product: dict[str, set] = {}
    variants_of: dict[UUID, list[dict]] = {}
    for r in skus:
        if r["sku"]:
            by_sku.setdefault(r["sku"].strip().lower(), []).append(r)
        for key in (r["product_name"], r["product_code"]):
            if key:
                by_product.setdefault(key.strip().lower(), set()).add(r["product_id"])
        variants_of.setdefault(r["product_id"], []).append(r)

    def get(row, key) -> str:
        j = cols.get(key)
        return _cell(row[j]) if j is not None and j < len(row) else ""

    matched, unmatched = [], []
    data_rows = 0
    for n, row in enumerate(rows[head + 1:], start=head + 2):
        texts = [_cell(c) for c in row]
        if not any(texts):
            continue
        first = next((t for t in texts if t), "")
        if re.match(r"^(grand\s*)?(sub\s*)?total\b", first, re.I):
            continue
        data_rows += 1
        if data_rows > MAX_ROWS:
            raise BusinessRulesError("TOO_MANY_ROWS", f"The file has more than {MAX_ROWS} item rows. Split it into smaller files.")
        sku, product, colour, size = get(row, "sku"), get(row, "product"), get(row, "colour"), get(row, "size")
        qty_text, rate_text = get(row, "qty"), get(row, "rate")
        what = sku or " / ".join(x for x in (product, colour, size) if x) or first

        def miss(reason):
            unmatched.append({"row": n, "text": what[:120], "reason": reason})

        qty = _number(qty_text) if qty_text else None
        if not qty_text:
            miss("No qty"); continue
        if qty is None:
            miss(f'Qty "{qty_text[:20]}" isn\'t a number'); continue
        if qty <= 0:
            miss("Qty must be more than 0"); continue
        if qty != qty.quantize(Decimal("0.0001")) or qty >= Decimal("100000000000"):
            miss(f"Qty {qty_text[:20]} has too many digits"); continue
        file_rate = None
        if rate_text:
            file_rate = _number(rate_text)
            if file_rate is None:
                miss(f'Rate "{rate_text[:20]}" isn\'t a number'); continue
            if file_rate < 0:
                miss("Rate can't be negative"); continue
            file_rate = file_rate.quantize(Decimal("0.01"))

        hit = None
        if sku:
            found = by_sku.get(sku.lower(), [])
            if len(found) == 1:
                hit = found[0]
            elif len(found) > 1:
                miss(f"{len(found)} SKUs are called {sku}"); continue
            elif not product:
                miss(f"No SKU called {sku}"); continue
        if hit is None:
            if not product:
                miss("No SKU or product given"); continue
            pids = by_product.get(product.lower(), set())
            if not pids:
                miss(f"No product called {product}"); continue
            if len(pids) > 1:
                miss(f"{len(pids)} products are called {product}; give the SKU"); continue
            options = variants_of[next(iter(pids))]
            if len(options) == 1 and options[0]["variant_id"] is None:
                if colour or size:
                    miss(f"{options[0]['product_name']} has no colours or sizes"); continue
                hit = options[0]
            else:
                pick = [o for o in options
                        if (not colour or (o["colour_name"] or "").lower() == colour.lower())
                        and (not size or (o["size_name"] or "").lower() == size.lower())]
                if not pick:
                    miss(f"{options[0]['product_name']} has no {' / '.join(x for x in (colour, size) if x) or 'such'} SKU"); continue
                if len(pick) > 1:
                    active = [o for o in pick if o.get("is_active", True)]
                    if len(active) == 1:
                        pick = active
                    else:
                        need = " and ".join(x for x, given in (("colour", colour), ("size", size)) if not given) or "SKU"
                        miss(f"{options[0]['product_name']} comes in more than one; give the {need}"); continue
                hit = pick[0]
        if not hit.get("is_active", True):
            miss(f"SKU {hit['sku']} is switched off"); continue
        matched.append({"row": n, "hit": hit, "quantity": qty, "file_rate": file_rate})

    prices = await PricingService(db).get_prices(
        company_id, [(m["hit"]["product_id"], m["hit"]["variant_id"], m["quantity"]) for m in matched],
        customer_id=customer_id, on_date=on_date, price_list_id=price_list_id,
    ) if matched else []
    per_box = await pieces_per_box(db, company_id, {m["hit"]["product_id"] for m in matched})
    lines = []
    for m, price in zip(matched, prices):
        h = m["hit"]
        lines.append({
            "row": m["row"], "product_id": h["product_id"], "variant_id": h["variant_id"], "sku": h["sku"],
            "product_name": h["product_name"], "colour_name": h["colour_name"], "size_name": h["size_name"],
            "unit_id": h["unit_id"], "hsn_code": h["hsn_code"], "gst_rate": h["gst_rate"],
            "quantity": m["quantity"], "rate": price.unit_price, "rate_source": price.source,
            "file_rate": m["file_rate"], "pieces_per_box": per_box.get(h["product_id"]),
        })
    return {"po_number": po, "po_date": po_date, "lines": lines, "unmatched": unmatched,
            "rows_read": data_rows, "total_qty": sum((l["quantity"] for l in lines), Decimal("0"))}
