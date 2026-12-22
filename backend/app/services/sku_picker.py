"""SKU picker for order forms ("Select products").

Lists a company's active SKUs (a product's active variants, or the product
itself when it has no variants) filtered by product name / code / SKU, brand,
category, sub-category, colours and sizes. Each row carries the rate from the
order's price list (same rules as `PricingService.get_price`, worked out for
all rows at once), stock in hand, what open order forms already hold, the
pieces per box from the product's style, HSN and GST.

Each filter's choices (facets) are worked out from the SKUs that match every
*other* filter, so picking a category narrows the colours and sizes offered,
and so on.
"""
from dataclasses import dataclass, field
from datetime import date
from decimal import Decimal
from uuid import UUID

from sqlalchemy import or_, select, text
from sqlalchemy.ext.asyncio import AsyncSession

from app.models.master import Brand, Category, Colour, HsnCode, Product, ProductVariant, Size, SubCategory
from app.models.production import Style
from app.services.pricing import PricingService
from app.utils.search import like_contains

MAX_ROWS = 1000


@dataclass
class PickerFilters:
    search: str | None = None
    brand_id: UUID | None = None
    category_id: UUID | None = None
    sub_category_id: UUID | None = None
    colour_ids: list[UUID] = field(default_factory=list)
    size_ids: list[UUID] = field(default_factory=list)
    customer_id: UUID | None = None
    price_list_id: UUID | None = None
    on_date: date | None = None


def _matches(row: dict, f: PickerFilters, skip: str | None = None) -> bool:
    checks = {
        "brand": not f.brand_id or row["brand_id"] == f.brand_id,
        "category": not f.category_id or row["category_id"] == f.category_id,
        "sub_category": not f.sub_category_id or row["sub_category_id"] == f.sub_category_id,
        "colour": not f.colour_ids or row["colour_id"] in f.colour_ids,
        "size": not f.size_ids or row["size_id"] in f.size_ids,
    }
    return all(ok for name, ok in checks.items() if name != skip)


async def stock_and_committed(
    db: AsyncSession, company_id: UUID, product_ids: set[UUID],
) -> tuple[dict, dict]:
    """In hand and held by open order forms (B2B and retail), by (product, variant). The same
    sums as `InventoryService.get_total_balance` and
    `SalesService.get_committed_quantity`, for many SKUs in one query each."""
    if not product_ids:
        return {}, {}
    ids = list(product_ids)
    stock = {
        (p, v): Decimal(q or 0) for p, v, q in (await db.execute(text("""
            SELECT product_id, variant_id, SUM(quantity * direction)
            FROM inventory_transactions
            WHERE company_id = :c AND product_id = ANY(:p)
            GROUP BY product_id, variant_id
        """), {"c": company_id, "p": ids})).all()
    }
    committed = {
        (p, v): Decimal(q or 0) for p, v, q in (await db.execute(text("""
            SELECT product_id, variant_id, SUM(q) FROM (
                SELECT soi.product_id, soi.variant_id, GREATEST(soi.quantity - soi.delivered_qty, 0) AS q
                FROM sales_order_items soi
                JOIN sales_orders so ON so.id = soi.sales_order_id
                WHERE so.company_id = :c AND so.status != 'cancelled' AND so.closed_short_at IS NULL
                  AND soi.product_id = ANY(:p)
                UNION ALL
                SELECT roi.product_id, roi.variant_id, GREATEST(roi.quantity - roi.packed_qty, 0)
                FROM retail_order_items roi
                JOIN retail_orders ro ON ro.id = roi.order_id
                WHERE ro.company_id = :c AND ro.status IN ('open', 'partial') AND roi.product_id = ANY(:p)
            ) held
            GROUP BY product_id, variant_id
        """), {"c": company_id, "p": ids})).all()
    }
    return stock, committed


def _sum_for(totals: dict, product_id: UUID, variant_id: UUID | None) -> Decimal:
    """A variant's own figure; a product-level row counts all of the product."""
    if variant_id is not None:
        return totals.get((product_id, variant_id), Decimal("0"))
    return sum((q for (p, _v), q in totals.items() if p == product_id), Decimal("0"))


async def pieces_per_box(db: AsyncSession, company_id: UUID, product_ids: set[UUID]) -> dict:
    """Pieces per box by product, from its (newest) style."""
    if not product_ids:
        return {}
    per_box: dict = {}
    for pid, ppb in (await db.execute(
        select(Style.product_id, Style.pieces_per_box)
        .where(Style.company_id == company_id, Style.product_id.in_(product_ids),
               Style.pieces_per_box.isnot(None), Style.pieces_per_box > 0)
        .order_by(Style.created_at.desc())
    )).all():
        per_box.setdefault(pid, ppb)
    return per_box


async def sku_rows(db: AsyncSession, company_id: UUID, search: str | None = None,
                   include_inactive: bool = False) -> list[dict]:
    """The company's SKUs: one row per variant, and a product with no
    variants at all is one row of its own. Switched-off variants are left
    out unless asked for (then marked `is_active` False)."""
    q = (
        select(
            Product.id, Product.name, Product.code, Product.brand_id, Product.category_id, Product.sub_category_id,
            Product.unit_id, HsnCode.hsn, HsnCode.gst_rate,
            ProductVariant.id, ProductVariant.sku, ProductVariant.is_active,
            ProductVariant.colour_id, Colour.name, ProductVariant.size_id, Size.name, Size.sort_order,
        )
        .select_from(Product)
        .outerjoin(ProductVariant, ProductVariant.product_id == Product.id)
        .outerjoin(Colour, Colour.id == ProductVariant.colour_id)
        .outerjoin(Size, Size.id == ProductVariant.size_id)
        .outerjoin(HsnCode, HsnCode.id == Product.hsn_id)
        .where(Product.company_id == company_id, Product.is_active.is_(True),
               Product.deleted_at.is_(None), Product.merged_into_id.is_(None))
    )
    if search and search.strip():
        pat = like_contains(search.strip())   # % and _ taken literally
        q = q.where(or_(Product.name.ilike(pat, escape="\\"), Product.code.ilike(pat, escape="\\"),
                        ProductVariant.sku.ilike(pat, escape="\\")))
    rows: list[dict] = []
    for (pid, pname, pcode, brand_id, cat_id, sub_id, unit_id, hsn, gst,
         vid, sku, v_active, colour_id, colour_name, size_id, size_name, size_order) in (await db.execute(q)).all():
        if vid is not None and not v_active and not include_inactive:
            continue
        rows.append({
            "product_id": pid, "variant_id": vid, "product_name": pname, "product_code": pcode, "sku": sku or pcode,
            "brand_id": brand_id, "category_id": cat_id, "sub_category_id": sub_id, "unit_id": unit_id,
            "hsn_code": hsn, "gst_rate": gst, "colour_id": colour_id, "colour_name": colour_name,
            "size_id": size_id, "size_name": size_name, "_size_order": size_order or 0,
            **({"is_active": vid is None or bool(v_active)} if include_inactive else {}),
        })
    return rows


async def picker(db: AsyncSession, company_id: UUID, f: PickerFilters, on_date: date) -> dict:
    rows = await sku_rows(db, company_id, f.search)

    facet_ids: dict[str, set] = {k: set() for k in ("brand", "category", "sub_category", "colour", "size")}
    cols = {"brand": "brand_id", "category": "category_id", "sub_category": "sub_category_id",
            "colour": "colour_id", "size": "size_id"}
    for r in rows:
        for name, col in cols.items():
            if r[col] is not None and _matches(r, f, skip=name):
                facet_ids[name].add(r[col])
    # A chosen value stays offered (so its chip keeps its name) even when other
    # filters leave nothing with it.
    for name, chosen in (("brand", [f.brand_id]), ("category", [f.category_id]), ("sub_category", [f.sub_category_id]),
                         ("colour", f.colour_ids), ("size", f.size_ids)):
        facet_ids[name].update(c for c in chosen if c)

    async def _names(model, ids, order=None):
        if not ids:
            return []
        stmt = select(model.id, model.name).where(model.id.in_(ids), model.company_id == company_id)
        stmt = stmt.order_by(*(order or [model.name]))
        return [{"id": i, "name": n} for i, n in (await db.execute(stmt)).all()]

    facets = {
        "brands": await _names(Brand, facet_ids["brand"]),
        "categories": await _names(Category, facet_ids["category"]),
        "sub_categories": await _names(SubCategory, facet_ids["sub_category"]),
        "colours": await _names(Colour, facet_ids["colour"]),
        "sizes": await _names(Size, facet_ids["size"], order=[Size.sort_order, Size.name]),
    }

    chosen = [r for r in rows if _matches(r, f)]
    chosen.sort(key=lambda r: (r["product_name"].lower(), (r["colour_name"] or "").lower(), r["_size_order"],
                               r["size_name"] or "", r["sku"] or ""))
    total = len(chosen)
    chosen = chosen[:MAX_ROWS]

    product_ids = {r["product_id"] for r in chosen}
    prices = await PricingService(db).get_prices(
        company_id, [(r["product_id"], r["variant_id"], Decimal("1")) for r in chosen],
        customer_id=f.customer_id, on_date=on_date, price_list_id=f.price_list_id,
    )
    stock, committed = await stock_and_committed(db, company_id, product_ids)
    per_box = await pieces_per_box(db, company_id, product_ids)
    out = []
    for r, price in zip(chosen, prices):
        in_hand = _sum_for(stock, r["product_id"], r["variant_id"])
        held = _sum_for(committed, r["product_id"], r["variant_id"])
        r.pop("_size_order")
        out.append({**r, "rate": price.unit_price, "rate_source": price.source,
                    "stock": in_hand, "committed": held, "free": in_hand - held,
                    "pieces_per_box": per_box.get(r["product_id"])})
    return {"rows": out, "total": total, "truncated": total > len(out), "facets": facets}
