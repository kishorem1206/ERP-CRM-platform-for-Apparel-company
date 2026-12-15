"""Materials endpoints: yarn, fabric, trims, fabric runs, lots."""
from uuid import UUID

from fastapi import APIRouter, HTTPException, Query
from sqlalchemy import select

from app.api.v1.deps import AuthUser, DBSession
from app.models.master import Brand, Product
from app.schemas.base import ApiResponse, PaginatedMeta
from app.schemas.materials import (
    FabricCreate, FabricRunCreate, FabricRunOut,
    LotOut, LotProductUpdate, TrimCreate, YarnCreate,
)
from app.services.materials import MaterialsService

router = APIRouter(prefix="/materials", tags=["materials"])


async def _resolve_product_name(db: DBSession, product_id: UUID | None) -> str | None:
    if not product_id:
        return None
    return (await db.execute(select(Product.name).where(Product.id == product_id))).scalar_one_or_none()


async def _resolve_brand_name(db: DBSession, brand_id: UUID | None) -> str | None:
    if not brand_id:
        return None
    return (await db.execute(select(Brand.name).where(Brand.id == brand_id))).scalar_one_or_none()


@router.post("/yarn", status_code=201)
async def add_yarn(body: YarnCreate, db: DBSession, user: AuthUser):
    user.require("materials.create")
    svc = MaterialsService(db)
    lot = await svc.create_yarn(body, user.company_id, user.user_id)
    await db.commit()
    await db.refresh(lot)
    out = LotOut.model_validate(lot)
    out.product_name = await _resolve_product_name(db, lot.product_id)
    out.brand_name = await _resolve_brand_name(db, lot.brand_id)
    return ApiResponse(success=True, data=out)


@router.post("/fabric", status_code=201)
async def add_fabric(body: FabricCreate, db: DBSession, user: AuthUser):
    user.require("materials.create")
    svc = MaterialsService(db)
    lot = await svc.create_fabric(body, user.company_id, user.user_id)
    await db.commit()
    await db.refresh(lot)
    out = LotOut.model_validate(lot)
    out.product_name = await _resolve_product_name(db, lot.product_id)
    out.brand_name = await _resolve_brand_name(db, lot.brand_id)
    return ApiResponse(success=True, data=out)


@router.post("/trims", status_code=201)
async def add_trim(body: TrimCreate, db: DBSession, user: AuthUser):
    user.require("materials.create")
    svc = MaterialsService(db)
    lot = await svc.create_trim(body, user.company_id, user.user_id)
    await db.commit()
    await db.refresh(lot)
    out = LotOut.model_validate(lot)
    out.product_name = await _resolve_product_name(db, lot.product_id)
    out.brand_name = await _resolve_brand_name(db, lot.brand_id)
    return ApiResponse(success=True, data=out)


@router.post("/fabric-runs", status_code=201)
async def create_fabric_run(body: FabricRunCreate, db: DBSession, user: AuthUser):
    user.require("materials.create")
    svc = MaterialsService(db)
    run = await svc.create_fabric_run(body, user.company_id, user.user_id)
    await db.commit()
    await db.refresh(run)
    return ApiResponse(success=True, data=FabricRunOut.model_validate(run))


@router.get("/lots/trim-types")
async def list_trim_types(db: DBSession, user: AuthUser):
    user.require("materials.view")
    svc = MaterialsService(db)
    rows = await svc.list_trim_types(user.company_id)
    return ApiResponse(success=True, data=[{"trim_type": t, "count": c} for t, c in rows])


_LOT_EXTRAS_SQL = """
    SELECT l.id,
           COALESCE(SUM(t.quantity * t.direction), 0) AS stock_qty,
           COALESCE(NULLIF(SUM(t.quantity) FILTER (WHERE t.direction = 1 AND t.transaction_type <> 'transfer_in'), 0),
                    SUM(t.quantity) FILTER (WHERE t.direction = 1)) AS received_qty,
           COALESCE(l.received_date, l.invoice_date, l.created_at::date) AS received_date,
           COALESCE(v.sku, p.code) AS sku, COALESCE(u.abbreviation, l.trim_unit, (array_agg(tu.abbreviation) FILTER (WHERE tu.abbreviation IS NOT NULL))[1]) AS unit,
           w.name AS warehouse_name, ven.name AS supplier_name, p.name AS product_name
    FROM inventory_lots l
    LEFT JOIN inventory_transactions t ON t.lot_id = l.id AND t.company_id = l.company_id
    LEFT JOIN units tu ON tu.id = t.unit_id
    LEFT JOIN products p ON p.id = l.product_id
    LEFT JOIN product_variants v ON v.id = l.variant_id
    LEFT JOIN units u ON u.id = p.unit_id
    LEFT JOIN warehouses w ON w.id = l.warehouse_id
    LEFT JOIN vendors ven ON ven.id = l.supplier_id
    WHERE l.company_id = :c AND l.id = ANY(:ids)
    GROUP BY l.id, l.received_date, l.invoice_date, l.created_at, v.sku, p.code, u.abbreviation, l.trim_unit, w.name, ven.name, p.name
"""


async def _lot_rows(db, user, lots) -> list[LotOut]:
    """LotOut for each lot, with its stock (ins less outs), what it received,
    SKU, unit, warehouse and supplier. Rates only with inventory.value."""
    from sqlalchemy import text
    ids = [lt.id for lt in lots]
    extras = {}
    if ids:
        res = await db.execute(text(_LOT_EXTRAS_SQL), {"c": str(user.company_id), "ids": ids})
        extras = {r["id"]: r for r in res.mappings().all()}
    brand_ids = {lt.brand_id for lt in lots if lt.brand_id}
    brands = {}
    if brand_ids:
        brands = {b.id: b.name for b in await db.execute(select(Brand.id, Brand.name).where(Brand.id.in_(brand_ids)))}
    see_cost = user.has_permission("inventory.value")
    out = []
    for lt in lots:
        o = LotOut.model_validate(lt)
        x = extras.get(lt.id) or {}
        for k in ("stock_qty", "received_qty", "received_date", "sku", "unit", "warehouse_name", "supplier_name", "product_name"):
            setattr(o, k, x.get(k))
        o.brand_name = brands.get(lt.brand_id)
        if not see_cost:
            o.unit_cost = None
        out.append(o)
    return out


@router.get("/lots")
async def list_lots(
    db: DBSession, user: AuthUser,
    material_type: str | None = None,
    trim_type: str | None = None,
    q: str | None = None,
    sort: str = "newest",
    page: int = Query(1, ge=1),
    page_size: int = Query(50, ge=1, le=200),
):
    """Lots, newest first (sort=lot / -lot / oldest), searchable with q."""
    user.require("materials.view")
    rows, total = await MaterialsService(db).list_lots(
        user.company_id, material_type=material_type, trim_type=trim_type,
        page=page, page_size=page_size, q=q, sort=sort,
    )
    return ApiResponse(
        success=True,
        data=await _lot_rows(db, user, rows),
        meta=PaginatedMeta(page=page, page_size=page_size, total=total),
    )


@router.get("/lots/{lot_id}")
async def get_lot(lot_id: UUID, db: DBSession, user: AuthUser):
    user.require("materials.view")
    from app.models.inventory import InventoryLot
    result = await db.execute(
        select(InventoryLot).where(
            InventoryLot.id == lot_id,
            InventoryLot.company_id == user.company_id,
        )
    )
    lot = result.scalar_one_or_none()
    if not lot:
        raise HTTPException(404, "Lot not found")
    out = (await _lot_rows(db, user, [lot]))[0]
    out.stock_product_ids = await MaterialsService(db).lot_stock_product_ids(lot.id)
    return ApiResponse(success=True, data=out)


@router.patch("/lots/{lot_id}/product")
async def link_lot_product(lot_id: UUID, body: LotProductUpdate, db: DBSession, user: AuthUser):
    user.require("materials.update")
    svc = MaterialsService(db)
    lot = await svc.link_lot_product(lot_id, body.product_id, user.company_id)
    if not lot:
        raise HTTPException(404, "Lot not found")
    await db.commit()
    await db.refresh(lot)
    out = (await _lot_rows(db, user, [lot]))[0]
    out.stock_product_ids = await svc.lot_stock_product_ids(lot.id)
    return ApiResponse(success=True, data=out)


@router.get("/fabric-runs")
async def list_fabric_runs(
    db: DBSession, user: AuthUser,
    status: str | None = None,
    page: int = 1,
    page_size: int = 50,
):
    user.require("materials.view")
    svc = MaterialsService(db)
    rows, total = await svc.list_fabric_runs(user.company_id, status=status, page=page, page_size=page_size)
    return ApiResponse(
        success=True,
        data=[FabricRunOut.model_validate(r) for r in rows],
        meta=PaginatedMeta(page=page, page_size=page_size, total=total),
    )
