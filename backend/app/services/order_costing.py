"""Order form costing and shortage (OBF phase 6).

Cost per SKU, first that applies:
  1. stock: what the line's pieces would cost leaving stock now, FIFO - the
     oldest batches still holding the SKU, at their own unit cost, up to the
     line's quantity (fewer if there is less in stock);
  2. the SKU's latest batch with a cost, even if it is used up - a
     production lot's cost per piece or a purchase rate;
  3. the SKU's cost price, else the product's.
Batches without a cost are skipped. A line with none of these has no cost
and is left out of the margin, which says how many lines that is.

Margin compares the line's taxable value (after its share of the order's
discounts, before tax) with its cost. Free lines sell for nothing, so their
cost comes straight off the margin.
"""
from __future__ import annotations

from decimal import Decimal
from typing import Any, Iterable
from uuid import UUID

from sqlalchemy import text
from sqlalchemy.ext.asyncio import AsyncSession

ZERO = Decimal("0")
CENT = Decimal("0.01")


async def sku_costs(db: AsyncSession, company_id: UUID,
                    lines: list[tuple[UUID, UUID | None, Decimal]]) -> list[dict[str, Any]]:
    """[(product_id, variant_id, qty)] -> [{unit_cost, source}] in the same order."""
    if not lines:
        return []
    pids = sorted({str(p) for p, _, _ in lines})
    params = {"c": str(company_id), "p": "{" + ",".join(pids) + "}"}
    batches = (await db.execute(text("""
        SELECT l.product_id, l.variant_id, l.unit_cost, l.source_type,
               COALESCE((SELECT SUM(t.quantity * t.direction) FROM inventory_transactions t
                         WHERE t.lot_id = l.id), 0) AS remaining
        FROM inventory_lots l
        WHERE l.company_id = :c AND l.product_id = ANY(CAST(CAST(:p AS text) AS uuid[])) AND l.unit_cost > 0
        ORDER BY COALESCE(l.received_date, l.invoice_date, l.created_at::date), l.created_at, l.id
    """), params)).all()
    prices = (await db.execute(text("""
        SELECT p.id AS product_id, v.id AS variant_id, p.cost_price AS product_cost, v.cost_price AS variant_cost
        FROM products p LEFT JOIN product_variants v ON v.product_id = p.id
        WHERE p.company_id = :c AND p.id = ANY(CAST(CAST(:p AS text) AS uuid[]))
    """), params)).all()
    product_cost = {r.product_id: r.product_cost for r in prices}
    variant_cost = {r.variant_id: r.variant_cost for r in prices if r.variant_id}

    by_sku: dict[tuple, list] = {}
    for b in batches:
        by_sku.setdefault((b.product_id, b.variant_id), []).append(b)

    out = []
    for pid, vid, qty in lines:
        layers = by_sku.get((pid, vid), [])
        need, taken, value = Decimal(qty), ZERO, ZERO
        for b in layers:                       # oldest first
            if need <= 0:
                break
            have = Decimal(b.remaining)
            if have <= 0:
                continue
            q = min(have, need)
            taken += q
            value += q * Decimal(b.unit_cost)
            need -= q
        if taken > 0:
            # Kept to 4 places so the line's cost (unit x qty) comes out exact.
            out.append({"unit_cost": (value / taken).quantize(Decimal("0.0001")), "source": "stock"})
            continue
        if layers:
            last = layers[-1]                  # newest
            src = {"production": "last_production", "purchase": "last_purchase"}.get(last.source_type or "", "last_batch")
            out.append({"unit_cost": Decimal(last.unit_cost).quantize(CENT), "source": src})
            continue
        price = variant_cost.get(vid) if vid else None
        price = price if price else product_cost.get(pid)
        if price:
            out.append({"unit_cost": Decimal(price).quantize(CENT), "source": "cost_price"})
        else:
            out.append({"unit_cost": None, "source": None})
    return out


def margins(lines: Iterable[dict[str, Any]], costs: list[dict[str, Any]]) -> dict[str, Any]:
    """lines: [{quantity, taxable_amount, is_free}] -> per-line cost and
    margin, and the order's."""
    rows = []
    cost_total = sale_total = ZERO
    unknown = below = 0
    for line, c in zip(lines, costs):
        qty = Decimal(line["quantity"])
        sale = ZERO if line.get("is_free") else Decimal(line["taxable_amount"])
        unit = c["unit_cost"]
        if unit is None:
            unknown += 1
            rows.append({"unit_cost": None, "source": None, "cost_amount": None, "margin": None,
                         "margin_pct": None, "below_cost": False})
            continue
        cost = (unit * qty).quantize(CENT)
        margin = sale - cost
        is_below = not line.get("is_free") and qty > 0 and sale < cost
        below += is_below
        cost_total += cost
        sale_total += sale
        rows.append({"unit_cost": unit, "source": c["source"], "cost_amount": cost, "margin": margin,
                     "margin_pct": (margin * 100 / sale).quantize(CENT) if sale else None,
                     "below_cost": is_below})
    margin = sale_total - cost_total
    return {"lines": rows, "cost_amount": cost_total, "sale_amount": sale_total, "margin": margin,
            "margin_pct": (margin * 100 / sale_total).quantize(CENT) if sale_total else None,
            "unknown_lines": unknown, "below_cost_lines": below}


async def shortage(db: AsyncSession, company_id: UUID, so) -> dict[str, Any]:
    """Per line of an order form: still to pack, in stock (all warehouses),
    held by the company's other open order forms, and short. Short lines are
    also summed per product, with the product's style, for planning a lot."""
    items = [i for i in so.items]
    pids = sorted({str(i.product_id) for i in items})
    if not pids:
        return {"lines": [], "products": []}
    params = {"c": str(company_id), "p": "{" + ",".join(pids) + "}", "so": str(so.id)}
    stock = {(r.product_id, r.variant_id): Decimal(r.q) for r in (await db.execute(text("""
        SELECT product_id, variant_id, SUM(quantity * direction) AS q FROM inventory_transactions
        WHERE company_id = :c AND product_id = ANY(CAST(CAST(:p AS text) AS uuid[])) GROUP BY product_id, variant_id
    """), params)).all()}
    held = {(r.product_id, r.variant_id): Decimal(r.q) for r in (await db.execute(text("""
        SELECT i.product_id, i.variant_id, SUM(GREATEST(i.quantity - i.delivered_qty, 0)) AS q
        FROM sales_order_items i JOIN sales_orders so ON so.id = i.sales_order_id
        WHERE so.company_id = :c AND so.id <> CAST(:so AS uuid) AND i.product_id = ANY(CAST(CAST(:p AS text) AS uuid[]))
          AND so.status != 'cancelled' AND so.closed_short_at IS NULL      -- as the stock check counts it
        GROUP BY i.product_id, i.variant_id
    """), params)).all()}
    styles = {r.product_id: (r.id, r.name, r.code) for r in (await db.execute(text("""
        SELECT DISTINCT ON (product_id) product_id, id, name, code FROM styles
        WHERE company_id = :c AND product_id = ANY(CAST(CAST(:p AS text) AS uuid[]))
        ORDER BY product_id, is_active DESC, created_at DESC
    """), params)).all()}
    sizes = {r.id: r.size_id for r in (await db.execute(text(
        "SELECT id, size_id FROM product_variants WHERE product_id = ANY(CAST(CAST(:p AS text) AS uuid[]))"), params)).all()}

    open_ = so.status in ("confirmed", "processing", "partial") and so.closed_short_at is None
    lines, products = [], {}
    # Lines of the same SKU share its free stock, first line first.
    used: dict[tuple, Decimal] = {}
    for i in items:
        key = (i.product_id, i.variant_id)
        left = max(i.quantity - i.delivered_qty, ZERO) if open_ else ZERO
        free = max(stock.get(key, ZERO) - held.get(key, ZERO), ZERO)
        avail = max(free - used.get(key, ZERO), ZERO)
        short = max(left - avail, ZERO)
        used[key] = used.get(key, ZERO) + min(left, avail)
        lines.append({"so_item_id": i.id, "product_id": i.product_id, "variant_id": i.variant_id,
                      "size_id": sizes.get(i.variant_id), "left": left, "in_stock": stock.get(key, ZERO),
                      "held_by_others": held.get(key, ZERO), "short": short})
        if short > 0:
            p = products.setdefault(i.product_id, {"product_id": i.product_id, "short": ZERO, "sizes": {},
                                                   "style": styles.get(i.product_id)})
            p["short"] += short
            sid = sizes.get(i.variant_id)
            if sid:
                p["sizes"][sid] = p["sizes"].get(sid, ZERO) + short
    out = []
    for p in products.values():
        st = p["style"]
        out.append({"product_id": p["product_id"], "short": p["short"],
                    "style_id": st[0] if st else None, "style_name": st[1] if st else None,
                    "sizes": [{"size_id": k, "short": v} for k, v in p["sizes"].items()]})
    return {"lines": lines, "products": out}
