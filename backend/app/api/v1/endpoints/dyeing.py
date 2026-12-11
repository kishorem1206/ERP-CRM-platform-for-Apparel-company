"""Fabric dyeing: list, record and view dyeings (grey SKU -> colour SKUs)."""
from datetime import date
from decimal import Decimal
from uuid import UUID

from fastapi import APIRouter, HTTPException
from pydantic import BaseModel, Field
from sqlalchemy import select, text

from app.services.sku import line_sku
from app.api.v1.deps import AuthUser, DBSession
from app.domain.business_rules import BusinessRulesError
from app.models.inventory import FabricDyeing
from app.models.master import Colour, Product, ProductVariant, Warehouse
from app.models.purchase import Vendor
from app.schemas.base import ApiResponse
from app.services.dyeing import DyeingService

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
        "created_at": r.created_at,
        "lines": [{
            "id": l.id, "colour_id": l.colour_id, "colour_name": colours.get(l.colour_id),
            "variant_id": l.variant_id, "sku": skus.get(l.variant_id), "quantity": l.quantity, "unit_cost": l.unit_cost,
        } for l in r.lines],
    } for r in rows]


@router.get("")
async def list_dyeings(db: DBSession, user: AuthUser, product_id: UUID | None = None):
    user.require("inventory.view")
    q = select(FabricDyeing).where(FabricDyeing.company_id == user.company_id)
    if product_id:
        q = q.where(FabricDyeing.product_id == product_id)
    rows = (await db.execute(q.order_by(FabricDyeing.dyeing_date.desc(), FabricDyeing.dyeing_number.desc()).limit(300))).scalars().all()
    return ApiResponse(success=True, data=await _out(db, list(rows)))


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


@router.post("", status_code=201)
async def create_dyeing(body: DyeingCreate, db: DBSession, user: AuthUser):
    user.require("inventory.create")
    try:
        dyeing = await DyeingService(db).create(body, user.company_id, user.user_id)
    except BusinessRulesError as e:
        raise HTTPException(400, e.message)
    return ApiResponse(success=True, data=(await _out(db, [dyeing]))[0], message=f"Dyeing {dyeing.dyeing_number} recorded")


@router.get("/{dyeing_id}")
async def get_dyeing(dyeing_id: UUID, db: DBSession, user: AuthUser):
    user.require("inventory.view")
    row = (await db.execute(
        select(FabricDyeing).where(FabricDyeing.id == dyeing_id, FabricDyeing.company_id == user.company_id)
    )).scalar_one_or_none()
    if not row:
        raise HTTPException(404, "Dyeing not found")
    return ApiResponse(success=True, data=(await _out(db, [row]))[0])
