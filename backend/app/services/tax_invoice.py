"""The printed tax invoice, in the layout the client's buyers know: company and
buyer blocks with state code and GSTIN, the order and dispatch block (order
forms, packing lists, bundles, transport, LR, e-way bill), the goods grouped by
product and colour with the sizes summed up ("S-9, M-10"), the totals with GST
by rate, the amount in words, terms, bank details and the signature box.

Two copies come from it: the tax invoice that goes inside the package (with
the bank details for payment), and the transporter's copy (without them).
"""
from datetime import datetime, timezone
from decimal import ROUND_HALF_UP, Decimal
from pathlib import Path
from typing import Any

from jinja2 import Environment, FileSystemLoader, select_autoescape
from weasyprint import HTML

from app.services.business_document import inr, qty

_TEMPLATES_DIR = Path(__file__).resolve().parent.parent / "templates"
_env = Environment(loader=FileSystemLoader(str(_TEMPLATES_DIR)), autoescape=select_autoescape(["html"]))

COPIES = {"tax": "Original for recipient", "transport": "Transporter copy", "proforma": "Not a tax invoice"}

_ONES = ["", "One", "Two", "Three", "Four", "Five", "Six", "Seven", "Eight", "Nine", "Ten", "Eleven", "Twelve",
         "Thirteen", "Fourteen", "Fifteen", "Sixteen", "Seventeen", "Eighteen", "Nineteen"]
_TENS = ["", "", "Twenty", "Thirty", "Forty", "Fifty", "Sixty", "Seventy", "Eighty", "Ninety"]


def _below_hundred(n: int) -> str:
    return _ONES[n] if n < 20 else " ".join(w for w in (_TENS[n // 10], _ONES[n % 10]) if w)


def _below_thousand(n: int) -> str:
    hundreds, rest = divmod(n, 100)
    return " ".join(w for w in ((f"{_ONES[hundreds]} Hundred" if hundreds else ""), _below_hundred(rest)) if w)


def number_in_words(n: int) -> str:
    """A whole number in words the Indian way: crore, lakh, thousand, hundred.
    Above 99 crore the crores are themselves counted in lakhs and thousands."""
    if n == 0:
        return "Zero"
    parts = []
    crore, n = divmod(n, 10_000_000)
    lakh, n = divmod(n, 100_000)
    thousand, n = divmod(n, 1000)
    if crore:
        parts.append(f"{number_in_words(crore)} Crore")
    if lakh:
        parts.append(f"{_below_hundred(lakh)} Lakh")
    if thousand:
        parts.append(f"{_below_hundred(thousand)} Thousand")
    if n:
        parts.append(_below_thousand(n))
    return " ".join(parts)


def amount_in_words(amount: Any) -> str:
    """"Rupees One Thousand One Hundred Sixteen Only", with paise when there are any."""
    value = Decimal(str(amount or 0)).quantize(Decimal("0.01"), rounding=ROUND_HALF_UP)
    sign = "Minus " if value < 0 else ""
    rupees, paise = divmod(int(abs(value) * 100), 100)
    words = f"{sign}Rupees {number_in_words(rupees)}"
    if paise:
        words += f" and {_below_hundred(paise)} Paise"
    return words + " Only"


def invoice_groups(lines: list[dict[str, Any]]) -> list[dict[str, Any]]:
    """Invoice lines grouped by product and colour at the same rate, discount,
    HSN and GST, with the sizes summed up as "S-9, M-10" (in size order) and
    the quantity and value (qty × rate) added up. Free items stay apart."""
    groups: dict[tuple, dict] = {}
    for l in lines:
        key = (l["product_name"] or "", l.get("colour") or "", bool(l.get("is_free")), l.get("unit") or "",
               Decimal(l["rate"]), Decimal(l.get("discount_pct") or 0), l.get("hsn") or "", Decimal(l.get("gst_rate") or 0))
        g = groups.setdefault(key, {"sizes": {}, "qty": Decimal("0"), "gross": Decimal("0"), "sku": l.get("sku"),
                                    "first": len(groups)})
        size = l.get("size")
        if size:
            order, total = g["sizes"].get(size, (l.get("size_order") or 0, Decimal("0")))
            g["sizes"][size] = (order, total + Decimal(l["qty"]))
        g["qty"] += Decimal(l["qty"])
        g["gross"] += Decimal(l["gross"])
    out = []
    for key in sorted(groups, key=lambda k: (k[0].lower(), k[1].lower(), k[2], k[4])):
        product, colour, free, unit, rate, disc, hsn, gst = key
        g = groups[key]
        sizes = sorted(g["sizes"].items(), key=lambda kv: (kv[1][0], kv[0]))
        out.append({
            "product": product or "—", "colour": colour or None, "free": free, "unit": unit or None,
            "sizes": ", ".join(f"{name}-{qty(q)}" for name, (_o, q) in sizes) or g["sku"] or None,
            "hsn": hsn or None, "gst_rate": qty(gst) if gst else None,
            "qty": qty(g["qty"]), "rate": "Free" if free else inr(rate),
            "discount": qty(disc) if disc else None, "amount": inr(g["gross"]),
            "gross": g["gross"],
        })
    return out


def gst_summary(lines: list[dict[str, Any]]) -> list[dict[str, Any]]:
    """Taxable value and tax at each GST rate, as the return wants it."""
    rates: dict[Decimal, dict[str, Decimal]] = {}
    for l in lines:
        if l.get("is_free"):
            continue
        r = rates.setdefault(Decimal(l.get("gst_rate") or 0), {k: Decimal("0") for k in ("taxable", "cgst", "sgst", "igst")})
        for k in r:
            r[k] += Decimal(l.get(k) or 0)
    return [{"rate": qty(rate), "half": qty(rate / 2), "taxable": inr(v["taxable"]), "cgst": inr(v["cgst"]),
             "sgst": inr(v["sgst"]), "igst": inr(v["igst"]), "has_cgst": v["cgst"] != 0, "has_igst": v["igst"] != 0}
            for rate, v in sorted(rates.items())]


def render_tax_invoice_pdf(*, company: dict, invoice: dict, billed_to: dict | None, shipped_to: dict | None,
                           groups: list[dict], totals: list[tuple[str, str]], gst: list[dict], bank: dict | None,
                           copy: str) -> bytes:
    return HTML(string=render_tax_invoice_html(
        company=company, invoice=invoice, billed_to=billed_to, shipped_to=shipped_to, groups=groups,
        totals=totals, gst=gst, bank=bank, copy=copy)).write_pdf()


def render_tax_invoice_html(*, company: dict, invoice: dict, billed_to: dict | None, shipped_to: dict | None,
                            groups: list[dict], totals: list[tuple[str, str]], gst: list[dict], bank: dict | None,
                            copy: str) -> str:
    """The HTML behind the PDF: kept separate so tests can read what prints."""
    return _env.get_template("tax_invoice.html").render(
        company=company, invoice=invoice, billed_to=billed_to, shipped_to=shipped_to, groups=groups,
        totals=totals, gst=gst, bank=bank if copy in ("tax", "proforma") else None, copy=copy, copy_label=COPIES[copy],
        generated_at=datetime.now(timezone.utc))


def render_eway_bill_html(e: dict) -> str:
    return _env.get_template("eway_bill.html").render(e=e)


def render_eway_bill_pdf(e: dict) -> bytes:
    return HTML(string=render_eway_bill_html(e)).write_pdf()
