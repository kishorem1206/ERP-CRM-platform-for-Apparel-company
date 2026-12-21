"""Packing Slip PDF — a printable document generated from an existing
Delivery record (ERP Upgrade §4). Not a generic report: this is a
document layout (customer block, SO reference, packing/dispatch info),
so it gets its own template rather than reusing report_export.py's
generic tabular renderer.
"""
from datetime import datetime, timezone
from decimal import Decimal
from pathlib import Path
from typing import Any

from jinja2 import Environment, FileSystemLoader, select_autoescape
from weasyprint import HTML

_TEMPLATES_DIR = Path(__file__).resolve().parent.parent / "templates"
_env = Environment(
    loader=FileSystemLoader(str(_TEMPLATES_DIR)),
    autoescape=select_autoescape(["html"]),
)


def _qty(v: Decimal) -> str:
    v = Decimal(v)
    return f"{v.normalize():f}" if v == v.to_integral() else f"{v.quantize(Decimal('0.01')).normalize():f}"


def packing_groups(lines: list[dict[str, Any]]) -> list[dict[str, Any]]:
    """Packed lines grouped by product and colour, with the sizes summed up
    as "S-9, M-10" (in size order), the quantity, unit and boxes. Free
    (complement) items are kept apart from paid ones."""
    groups: dict[tuple, dict] = {}
    for l in lines:
        key = (l["product_name"] or "", l.get("colour") or "", bool(l.get("is_free")), l.get("unit") or "")
        g = groups.setdefault(key, {"product": l["product_name"], "colour": l.get("colour"), "free": bool(l.get("is_free")),
                                    "unit": l.get("unit"), "sizes": {}, "qty": Decimal("0"), "boxes": Decimal("0"),
                                    "has_boxes": False, "sku": l.get("sku")})
        size = l.get("size")
        if size:
            order, total = g["sizes"].get(size, (l.get("size_order") or 0, Decimal("0")))
            g["sizes"][size] = (order, total + Decimal(l["qty"]))
        else:
            g["sku"] = g["sku"] or l.get("sku")
        g["qty"] += Decimal(l["qty"])
        if l.get("boxes") is not None:
            g["boxes"] += Decimal(l["boxes"])
            g["has_boxes"] = True
    out = []
    for key in sorted(groups, key=lambda k: (k[0].lower(), k[1].lower(), k[2])):
        g = groups[key]
        sizes = sorted(g["sizes"].items(), key=lambda kv: (kv[1][0], kv[0]))
        out.append({
            "product": g["product"], "colour": g["colour"], "free": g["free"], "unit": g["unit"],
            "sizes": ", ".join(f"{name}-{_qty(q)}" for name, (_o, q) in sizes),
            "sku": None if sizes else g["sku"],
            "qty": _qty(g["qty"]), "boxes": _qty(g["boxes"]) if g["has_boxes"] else None,
        })
    return out


def render_packing_slip_pdf(
    company: dict[str, Any],
    delivery: dict[str, Any],
    sales_order: dict[str, Any] | None,
    billed_to: dict[str, Any] | None,
    shipped_to: dict[str, Any] | None,
    groups: list[dict[str, Any]],
    totals: dict[str, Any],
) -> bytes:
    template = _env.get_template("packing_slip.html")
    html = template.render(
        company=company, delivery=delivery, sales_order=sales_order,
        billed_to=billed_to, shipped_to=shipped_to, groups=groups, totals=totals,
        generated_at=datetime.now(timezone.utc),
    )
    return HTML(string=html).write_pdf()


def render_work_copy_pdf(company: dict[str, Any], order: dict[str, Any], groups: list[dict[str, Any]],
                         totals: dict[str, Any]) -> bytes:
    """The order form for the team: what to make and pack, without prices."""
    html = _env.get_template("work_copy.html").render(
        company=company, order=order, groups=groups, totals=totals, generated_at=datetime.now(timezone.utc))
    return HTML(string=html).write_pdf()


def work_copy_filename(ref: str) -> str:
    safe = "".join(c if (c.isalnum() or c in ("-", "_")) else "_" for c in ref).strip("_")
    return f"WorkCopy_{safe or 'Order'}.pdf"


def packing_slip_filename(delivery_number: str) -> str:
    safe = "".join(c if (c.isalnum() or c in ("-", "_")) else "_" for c in delivery_number).strip("_")
    return f"PackingList_{safe or 'Delivery'}.pdf"
