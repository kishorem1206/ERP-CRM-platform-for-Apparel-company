"""Fabric dyeing: list, record and view dyeings (grey SKU -> colour SKUs)."""
from datetime import date
from decimal import Decimal
from uuid import UUID

from fastapi import APIRouter, HTTPException
from pydantic import BaseModel, Field
from sqlalchemy import func, or_, select, text

from app.services.sku import line_sku
from app.api.v1.deps import AuthUser, DBSession
from app.domain.business_rules import BusinessRulesError
from app.models.inventory import FabricDyeing, FabricDyeingLine
from app.models.master import Colour, Product, ProductVariant, Warehouse
from app.models.purchase import Vendor
from app.schemas.base import ApiResponse, PaginatedMeta
from app.services.dyeing import DyeingService
from app.utils.search import like_contains

router = APIRouter(prefix="/inventory/dyeings", tags=["inventory"])


class DyeingLineIn(BaseModel):
    colour_id: UUID
    quantity: Decimal = Field(..., gt=0)


class DyeingCreate(BaseModel):
    product_id: UUID
    from_variant_id: UUID | None = None
    warehouse_id: UUID
    vendor_id: UUID | None = None
    dyeing_date: date | None = None
    input_qty: Decimal = Field(..., gt=0)
    rate_per_kg: Decimal | None = Field(None, ge=0)
    dyeing_charge: Decimal | None = Field(None, ge=0)
    notes: str | None = None
    lines: list[DyeingLineIn]


async def _out(db, rows: list[FabricDyeing]) -> list[dict]:
    if not rows:
        return []
    variant_ids = {r.from_variant_id for r in rows if r.from_variant_id} | {l.variant_id for r in rows for l in r.lines}
    skus = dict((await db.execute(select(ProductVariant.id, ProductVariant.sku).where(ProductVariant.id.in_(variant_ids)))).all()) if variant_ids else {}
    products = {p.id: p for p in (await db.execute(select(Product.id, Product.name, Product.code).where(Product.id.in_({r.product_id for r in rows})))).all()}
    whs = dict((await db.execute(select(Warehouse.id, Warehouse.name).where(Warehouse.id.in_({r.warehouse_id for r in rows})))).all())
    vendor_ids = {r.vendor_id for r in rows if r.vendor_id}
    vendors = dict((await db.execute(select(Vendor.id, Vendor.name).where(Vendor.id.in_(vendor_ids)))).all()) if vendor_ids else {}
    colour_ids = {l.colour_id for r in rows for l in r.lines}
    colours = dict((await db.execute(select(Colour.id, Colour.name).where(Colour.id.in_(colour_ids)))).all()) if colour_ids else {}
    return [{
        "id": r.id, "dyeing_number": r.dyeing_number, "dyeing_date": r.dyeing_date,
        "product_id": r.product_id, "product_name": products[r.product_id].name if r.product_id in products else None,
        "product_code": products[r.product_id].code if r.product_id in products else None,
        "from_variant_id": r.from_variant_id,
        "from_sku": line_sku(skus.get(r.from_variant_id) if r.from_variant_id else None,
                             products[r.product_id].code if r.product_id in products else None),
        "warehouse_id": r.warehouse_id, "warehouse_name": whs.get(r.warehouse_id),
        "vendor_id": r.vendor_id, "vendor_name": vendors.get(r.vendor_id),
        "input_qty": r.input_qty, "output_qty": r.output_qty, "gain_loss_qty": r.output_qty - r.input_qty,
        "grey_cost": r.grey_cost, "rate_per_kg": r.rate_per_kg, "dyeing_charge": r.dyeing_charge, "notes": r.notes,
        "created_at": r.created_at, "status": r.status, "cancelled_at": r.cancelled_at, "cancel_reason": r.cancel_reason,
        "lines": [{
            "id": l.id, "colour_id": l.colour_id, "colour_name": colours.get(l.colour_id),
            "variant_id": l.variant_id, "sku": skus.get(l.variant_id), "quantity": l.quantity, "unit_cost": l.unit_cost,
        } for l in r.lines],
    } for r in rows]


_COSTS = ("grey_cost", "rate_per_kg", "dyeing_charge")


def _hide_costs(rows: list[dict], user) -> list[dict]:
    """Costs only for users with inventory.value, as on the other stock pages."""
    if user.has_permission("inventory.value"):
        return rows
    for r in rows:
        for k in _COSTS:
            r[k] = None
        for l in r["lines"]:
            l["unit_cost"] = None
    return rows


@router.get("")
async def list_dyeings(
    db: DBSession, user: AuthUser, product_id: UUID | None = None, vendor_id: UUID | None = None,
    from_date: date | None = None, to_date: date | None = None, status: str | None = None,
    q: str | None = None, page: int = 1, page_size: int = 50,
):
    """Dyeings, newest first, a page at a time. q matches the dyeing number,
    the fabric, its SKUs, the dyer and the notes."""
    user.require("inventory.view")
    page, page_size = max(page, 1), min(max(page_size, 1), 200)
    cond = [FabricDyeing.company_id == user.company_id]
    if product_id:
        cond.append(FabricDyeing.product_id == product_id)
    if vendor_id:
        cond.append(FabricDyeing.vendor_id == vendor_id)
    if from_date:
        cond.append(FabricDyeing.dyeing_date >= from_date)
    if to_date:
        cond.append(FabricDyeing.dyeing_date <= to_date)
    if status in ("done", "cancelled"):
        cond.append(FabricDyeing.status == status)
    if q and q.strip():
        pat = like_contains(q.strip())
        line_sku = select(FabricDyeingLine.dyeing_id).join(ProductVariant, ProductVariant.id == FabricDyeingLine.variant_id) \
            .where(ProductVariant.sku.ilike(pat, escape="\\"))
        cond.append(or_(
            FabricDyeing.dyeing_number.ilike(pat, escape="\\"),
            FabricDyeing.notes.ilike(pat, escape="\\"),
            FabricDyeing.product_id.in_(select(Product.id).where(
                Product.company_id == user.company_id,
                or_(Product.name.ilike(pat, escape="\\"), Product.code.ilike(pat, escape="\\")))),
            FabricDyeing.vendor_id.in_(select(Vendor.id).where(Vendor.company_id == user.company_id, Vendor.name.ilike(pat, escape="\\"))),
            FabricDyeing.from_variant_id.in_(select(ProductVariant.id).where(ProductVariant.sku.ilike(pat, escape="\\"))),
            FabricDyeing.id.in_(line_sku),
        ))
    total = (await db.execute(select(func.count()).select_from(FabricDyeing).where(*cond))).scalar() or 0
    rows = (await db.execute(
        select(FabricDyeing).where(*cond)
        .order_by(FabricDyeing.dyeing_date.desc(), FabricDyeing.dyeing_number.desc())
        .offset((page - 1) * page_size).limit(page_size)
    )).scalars().all()
    return ApiResponse(success=True, data=_hide_costs(await _out(db, list(rows)), user),
                       meta=PaginatedMeta(page=page, page_size=page_size, total=total))


@router.get("/sources")
async def grey_sources(product_id: UUID, warehouse_id: UUID, db: DBSession, user: AuthUser):
    """What of this fabric can be sent for dyeing from this warehouse: its
    general stock (no SKU) and each SKU, with the kg on hand."""
    user.require("inventory.view")
    rows = (await db.execute(text("""
        SELECT t.variant_id, v.sku, v.dia, c.name AS colour, SUM(t.quantity * t.direction) AS balance
        FROM inventory_transactions t
        JOIN products p ON p.id = t.product_id
        LEFT JOIN product_variants v ON v.id = t.variant_id
        LEFT JOIN colours c ON c.id = v.colour_id
        WHERE t.company_id = :c AND t.product_id = :p AND t.warehouse_id = :w
        GROUP BY t.variant_id, v.sku, v.dia, v.colour_id, c.name
        HAVING SUM(t.quantity * t.direction) > 0
        ORDER BY (v.colour_id IS NOT NULL), v.sku NULLS FIRST
    """), {"c": str(user.company_id), "p": str(product_id), "w": str(warehouse_id)})).mappings().all()
    return ApiResponse(success=True, data=[dict(r) for r in rows])


def _fail(e: BusinessRulesError):
    raise HTTPException(404 if e.code == "NOT_FOUND" else 422, e.message)


@router.post("", status_code=201)
async def create_dyeing(body: DyeingCreate, db: DBSession, user: AuthUser):
    user.require("inventory.create")
    try:
        dyeing = await DyeingService(db).create(body, user.company_id, user.user_id)
    except BusinessRulesError as e:
        _fail(e)
    return ApiResponse(success=True, data=_hide_costs(await _out(db, [dyeing]), user)[0], message=f"Dyeing {dyeing.dyeing_number} recorded")


@router.get("/{dyeing_id}")
async def get_dyeing(dyeing_id: UUID, db: DBSession, user: AuthUser):
    user.require("inventory.view")
    row = (await db.execute(
        select(FabricDyeing).where(FabricDyeing.id == dyeing_id, FabricDyeing.company_id == user.company_id)
    )).scalar_one_or_none()
    if not row:
        raise HTTPException(404, "Dyeing not found")
    return ApiResponse(success=True, data=_hide_costs(await _out(db, [row]), user)[0])


@router.put("/{dyeing_id}")
async def update_dyeing(dyeing_id: UUID, body: DyeingCreate, db: DBSession, user: AuthUser):
    """Correct a dyeing while none of its dyed fabric has been used: its stock
    is taken back and booked again from the corrected figures."""
    user.require("inventory.create")
    try:
        dyeing = await DyeingService(db).update(dyeing_id, body, user.company_id, user.user_id)
    except BusinessRulesError as e:
        _fail(e)
    return ApiResponse(success=True, data=_hide_costs(await _out(db, [dyeing]), user)[0], message=f"Dyeing {dyeing.dyeing_number} corrected")


class DyeingCancel(BaseModel):
    reason: str | None = None


@router.post("/{dyeing_id}/cancel")
async def cancel_dyeing(dyeing_id: UUID, body: DyeingCancel, db: DBSession, user: AuthUser):
    """Cancel a dyeing: grey fabric returns to stock and the colour batches
    are removed. The record is kept, marked cancelled."""
    user.require("inventory.create")
    try:
        dyeing = await DyeingService(db).cancel(dyeing_id, body.reason, user.company_id, user.user_id)
    except BusinessRulesError as e:
        _fail(e)
    return ApiResponse(success=True, data=_hide_costs(await _out(db, [dyeing]), user)[0], message=f"Dyeing {dyeing.dyeing_number} cancelled")
