"""Yarn to Fabric Production, and batch-level stock (fabric / yarn / trims):
stock by batch and by SKU with reserved / available / FIFO value / age, a
batch's ledger, and its traceability (supplier or the yarn batches it was
made from, and the garment lots that used it)."""
from datetime import date
from decimal import Decimal
from uuid import UUID

from fastapi import APIRouter, HTTPException
from pydantic import BaseModel, Field
from sqlalchemy import select, text

from app.api.v1.deps import AuthUser, DBSession
from app.domain.business_rules import BusinessRulesError
from app.models.inventory import FabricProduction, InventoryLot
from app.models.master import Product, Warehouse
from app.models.purchase import Vendor
from app.schemas.base import ApiResponse
from app.services.fabric_production import FabricProductionService
from app.services.inventory import InventoryService

router = APIRouter(prefix="/inventory", tags=["inventory"])
# Yarn to Fabric Production sits in the Production module.
production_router = APIRouter(prefix="/production", tags=["production"])


def _fail(e: BusinessRulesError):
    raise HTTPException(404 if e.code == "NOT_FOUND" else 400, e.message)


# ── Schemas ─────────────────────────────────────────────────────────────────

class ProcessIn(BaseModel):
    process_master_id: UUID | None = None          # pick from the Process master (fills its defaults)
    process_name: str | None = Field(None, max_length=100)   # or a one-off step name
    mode: str | None = Field(None, pattern="^(internal|external)$")
    vendor_id: UUID | None = None
    tolerance_pct: Decimal | None = Field(None, ge=0, le=100)
    rate: Decimal | None = Field(None, ge=0)


class ProductionCreate(BaseModel):
    product_id: UUID
    dia: Decimal | None = Field(None, gt=0)
    colour_id: UUID | None = None
    gsm: Decimal | None = Field(None, gt=0)
    knit_type: str | None = None
    planned_output_qty: Decimal | None = Field(None, gt=0)
    output_warehouse_id: UUID | None = None
    notes: str | None = None
    processes: list[ProcessIn] = []


class ProductionUpdate(BaseModel):
    dia: Decimal | None = None
    colour_id: UUID | None = None
    gsm: Decimal | None = None
    knit_type: str | None = None
    planned_output_qty: Decimal | None = None
    output_warehouse_id: UUID | None = None
    start_date: date | None = None
    notes: str | None = None


class ProcessUpdate(BaseModel):
    process_name: str | None = Field(None, min_length=1, max_length=100)
    mode: str | None = Field(None, pattern="^(internal|external)$")
    vendor_id: UUID | None = None
    input_qty: Decimal | None = Field(None, ge=0)
    input_unit: str | None = None
    output_qty: Decimal | None = Field(None, ge=0)
    output_unit: str | None = None
    wastage_qty: Decimal | None = Field(None, ge=0)
    rejected_qty: Decimal | None = Field(None, ge=0)
    tolerance_pct: Decimal | None = Field(None, ge=0, le=100)
    rate: Decimal | None = Field(None, ge=0)
    cost: Decimal | None = Field(None, ge=0)
    start_date: date | None = None
    completed_date: date | None = None
    status: str | None = Field(None, pattern="^(pending|in_process|completed|skipped)$")
    remarks: str | None = None


class YarnLine(BaseModel):
    product_id: UUID
    variant_id: UUID | None = None
    inventory_lot_id: UUID | None = None   # a particular batch; else oldest first
    quantity: Decimal = Field(..., gt=0)


class YarnIssue(BaseModel):
    warehouse_id: UUID
    issue_date: date | None = None
    lines: list[YarnLine] = Field(..., min_length=1)


class YarnReturn(BaseModel):
    quantity: Decimal = Field(..., gt=0)


class ProductionComplete(BaseModel):
    output_qty: Decimal = Field(..., gt=0)
    rejected_qty: Decimal | None = Field(None, ge=0)
    other_cost: Decimal | None = Field(None, ge=0)
    output_warehouse_id: UUID | None = None
    location_id: UUID | None = None
    completed_date: date | None = None
    quality_status: str | None = Field(None, pattern="^(passed|hold|failed)$")
    gsm: Decimal | None = None
    dia: Decimal | None = None
    colour_id: UUID | None = None
    knit_type: str | None = None
    close_open_processes: bool = False


# ── Output ──────────────────────────────────────────────────────────────────

async def _names(db, model, ids) -> dict:
    ids = {i for i in ids if i}
    if not ids:
        return {}
    col = model.lot_number if model is InventoryLot else model.name
    return dict((await db.execute(select(model.id, col).where(model.id.in_(ids)))).all())


async def _production_out(db, svc: FabricProductionService, rows: list[FabricProduction], detail: bool = False) -> list[dict]:
    if not rows:
        return []
    products = await _names(db, Product, [r.product_id for r in rows] + [i.product_id for r in rows for i in r.inputs])
    whs = await _names(db, Warehouse, [r.output_warehouse_id for r in rows] + [i.warehouse_id for r in rows for i in r.inputs])
    vendors = await _names(db, Vendor, [p.vendor_id for r in rows for p in r.processes])
    batches = await _names(db, InventoryLot, [r.output_lot_id for r in rows] + [i.inventory_lot_id for r in rows for i in r.inputs])
    lot_ids = {r.production_lot_id for r in rows if r.production_lot_id}
    lots = dict((await db.execute(text("SELECT id, lot_number FROM production_lots WHERE id = ANY(:ids)"), {"ids": list(lot_ids)})).all()) if lot_ids else {}
    skus = {}
    vids = {r.variant_id for r in rows if r.variant_id}
    if vids:
        skus = dict((await db.execute(text("SELECT id, sku FROM product_variants WHERE id = ANY(:ids)"), {"ids": list(vids)})).all())
    out = []
    for r in rows:
        yarn_qty = svc.yarn_net_qty(r)
        item = {
            "id": r.id, "production_number": r.production_number, "status": r.status,
            "product_id": r.product_id, "product_name": products.get(r.product_id),
            "variant_id": r.variant_id, "sku": skus.get(r.variant_id),
            "gsm": r.gsm, "dia": r.dia, "colour": r.colour, "knit_type": r.knit_type,
            "planned_output_qty": r.planned_output_qty, "output_warehouse_id": r.output_warehouse_id,
            "output_warehouse_name": whs.get(r.output_warehouse_id),
            "start_date": r.start_date, "completed_date": r.completed_date,
            "yarn_issued_qty": yarn_qty, "yarn_cost": svc.yarn_cost(r) if r.status != "completed" else r.yarn_cost,
            "process_cost": r.process_cost if r.status == "completed" else sum((p.cost or 0 for p in r.processes if p.status != "skipped"), Decimal("0")),
            "other_cost": r.other_cost, "total_cost": r.total_cost, "cost_per_unit": r.cost_per_unit,
            "output_qty": r.output_qty, "rejected_qty": r.rejected_qty,
            "wastage_qty": (yarn_qty - (r.output_qty or 0) - (r.rejected_qty or 0)) if r.status == "completed" else None,
            "output_lot_id": r.output_lot_id, "output_lot_number": batches.get(r.output_lot_id),
            "quality_status": r.quality_status, "notes": r.notes, "created_at": r.created_at,
            "production_lot_id": r.production_lot_id, "production_lot_number": lots.get(r.production_lot_id),
            "processes": [{
                "id": p.id, "seq": p.seq, "process_name": p.process_name, "process_master_id": p.process_master_id,
                "mode": p.mode, "vendor_id": p.vendor_id,
                "vendor_name": vendors.get(p.vendor_id), "input_qty": p.input_qty, "input_unit": p.input_unit,
                "output_qty": p.output_qty, "output_unit": p.output_unit, "wastage_qty": p.wastage_qty,
                "rejected_qty": p.rejected_qty, "tolerance_pct": p.tolerance_pct, "rate": p.rate, "cost": p.cost,
                "start_date": p.start_date, "completed_date": p.completed_date, "status": p.status, "remarks": p.remarks,
                "warning": svc.process_warnings(p),
            } for p in r.processes],
        }
        if detail:
            issued_by_yarn: dict = {}
            for i in r.inputs:
                issued_by_yarn[i.product_id] = issued_by_yarn.get(i.product_id, Decimal("0")) + i.quantity - i.returned_qty
            item["yarn_plans"] = [{
                "id": y.id, "product_id": y.product_id, "yarn_name": y.yarn_name, "consumption_pct": y.consumption_pct,
                "planned_qty": y.planned_qty, "issued_qty": issued_by_yarn.get(y.product_id, Decimal("0")) if y.product_id else None,
            } for y in r.yarn_plans]
            item["inputs"] = [{
                "id": i.id, "product_id": i.product_id, "product_name": products.get(i.product_id),
                "inventory_lot_id": i.inventory_lot_id, "lot_number": batches.get(i.inventory_lot_id),
                "warehouse_name": whs.get(i.warehouse_id), "quantity": i.quantity, "returned_qty": i.returned_qty,
                "unit_cost": i.unit_cost, "total_cost": i.total_cost, "issue_date": i.issue_date,
            } for i in sorted(r.inputs, key=lambda i: (i.issue_date, i.created_at))]
        out.append(item)
    return out


async def _one(db, svc, prod) -> dict:
    await db.refresh(prod, ["inputs", "processes", "yarn_plans"])
    return (await _production_out(db, svc, [prod], detail=True))[0]


# ── Fabric productions ──────────────────────────────────────────────────────

@production_router.get("/fabric-productions")
async def list_productions(db: DBSession, user: AuthUser, status: str | None = None):
    user.require("production.view")
    q = select(FabricProduction).where(FabricProduction.company_id == user.company_id)
    if status:
        q = q.where(FabricProduction.status == status)
    rows = (await db.execute(q.order_by(FabricProduction.created_at.desc()).limit(300))).scalars().all()
    return ApiResponse(success=True, data=await _production_out(db, FabricProductionService(db), list(rows)))


@production_router.post("/fabric-productions", status_code=201)
async def create_production(body: ProductionCreate, db: DBSession, user: AuthUser):
    user.require("production.create")
    svc = FabricProductionService(db)
    try:
        prod = await svc.create(body, user.company_id, user.user_id)
    except BusinessRulesError as e:
        _fail(e)
    return ApiResponse(success=True, data=await _one(db, svc, prod), message=f"{prod.production_number} created")


@production_router.get("/fabric-productions/{production_id}")
async def get_production(production_id: UUID, db: DBSession, user: AuthUser):
    user.require("production.view")
    svc = FabricProductionService(db)
    try:
        prod = await svc.get(production_id, user.company_id)
    except BusinessRulesError as e:
        _fail(e)
    return ApiResponse(success=True, data=await _one(db, svc, prod))


async def _act(db, user, fn, production_id=None, message=None):
    user.require("production.create")
    svc = FabricProductionService(db)
    try:
        result = await fn(svc)
    except BusinessRulesError as e:
        _fail(e)
    prod = await svc.get(production_id or result.production_id, user.company_id)
    return ApiResponse(success=True, data=await _one(db, svc, prod), message=message)


@production_router.patch("/fabric-productions/{production_id}")
async def update_production(production_id: UUID, body: ProductionUpdate, db: DBSession, user: AuthUser):
    return await _act(db, user, lambda s: s.update(production_id, body, user.company_id), production_id, "Saved")


@production_router.post("/fabric-productions/{production_id}/processes", status_code=201)
async def add_process(production_id: UUID, body: ProcessIn, db: DBSession, user: AuthUser):
    return await _act(db, user, lambda s: s.add_process(production_id, body, user.company_id), production_id, "Process added")


@production_router.patch("/fabric-productions/processes/{process_id}")
async def update_process(process_id: UUID, body: ProcessUpdate, db: DBSession, user: AuthUser):
    return await _act(db, user, lambda s: s.update_process(process_id, body, user.company_id), message="Process saved")


@production_router.delete("/fabric-productions/processes/{process_id}")
async def delete_process(process_id: UUID, db: DBSession, user: AuthUser):
    user.require("production.create")
    svc = FabricProductionService(db)
    try:
        await svc.delete_process(process_id, user.company_id)
    except BusinessRulesError as e:
        _fail(e)
    return ApiResponse(success=True, data=None, message="Process removed")


@production_router.post("/fabric-productions/{production_id}/issue-yarn")
async def issue_yarn(production_id: UUID, body: YarnIssue, db: DBSession, user: AuthUser):
    return await _act(db, user, lambda s: s.issue_yarn(production_id, body, user.company_id, user.user_id), production_id, "Yarn issued")


@production_router.post("/fabric-productions/inputs/{input_id}/return")
async def return_yarn(input_id: UUID, body: YarnReturn, db: DBSession, user: AuthUser):
    async def go(s):
        prod = await s.return_yarn(input_id, body.quantity, user.company_id, user.user_id)
        return prod
    user.require("production.create")
    svc = FabricProductionService(db)
    try:
        prod = await go(svc)
    except BusinessRulesError as e:
        _fail(e)
    return ApiResponse(success=True, data=await _one(db, svc, prod), message="Yarn returned to its batch")


@production_router.post("/fabric-productions/{production_id}/complete")
async def complete_production(production_id: UUID, body: ProductionComplete, db: DBSession, user: AuthUser):
    return await _act(db, user, lambda s: s.complete(production_id, body, user.company_id, user.user_id), production_id,
                      "Fabric received into stock")


@production_router.post("/fabric-productions/{production_id}/cancel")
async def cancel_production(production_id: UUID, db: DBSession, user: AuthUser):
    return await _act(db, user, lambda s: s.cancel(production_id, user.company_id, user.user_id), production_id,
                      "Cancelled; yarn returned to its batches")


# ── Batch stock ─────────────────────────────────────────────────────────────

_BATCH_SQL = """
    WITH bal AS (
        SELECT t.lot_id, t.warehouse_id,
               SUM(t.quantity * t.direction) AS on_hand,
               SUM(CASE WHEN t.direction = 1 AND t.transaction_type IN ('stock_in', 'adjustment') THEN t.quantity ELSE 0 END) AS received,
               SUM(CASE WHEN t.direction = -1 AND t.reference_type IN ('material_issue', 'fabric_production') THEN t.quantity ELSE 0 END) AS issued
        FROM inventory_transactions t
        WHERE t.company_id = :c AND t.lot_id IS NOT NULL
        GROUP BY t.lot_id, t.warehouse_id
    ), res AS (
        SELECT inventory_lot_id, warehouse_id, SUM(quantity - issued_qty) AS reserved
        FROM lot_material_allocations WHERE company_id = :c AND status = 'reserved'
        GROUP BY inventory_lot_id, warehouse_id
    )
    SELECT l.id, l.lot_number, l.material_type, l.product_id, p.name AS product_name, p.code AS product_code,
           l.variant_id, v.sku, bal.warehouse_id, w.name AS warehouse_name, loc.name AS location_name,
           l.source_type, l.source_id, l.supplier_id, ven.name AS supplier_name, l.invoice_number, l.supplier_batch_no,
           COALESCE(l.received_date, l.invoice_date, l.created_at::date) AS received_date, l.manufactured_date,
           l.colour, l.gsm, l.diameter_inches AS dia, l.yarn_count, l.construction AS knit_type,
           COALESCE(l.blend_composition, p.fabric_composition) AS composition, p.fabric_type,
           l.quality_status, l.rejected_qty, l.unit_cost,
           bal.received, bal.issued, bal.on_hand, COALESCE(res.reserved, 0) AS reserved,
           bal.on_hand - COALESCE(res.reserved, 0) AS available,
           ROUND(bal.on_hand * COALESCE(l.unit_cost, 0), 2) AS value,
           GREATEST(0, (now() AT TIME ZONE 'Asia/Kolkata')::date - COALESCE(l.received_date, l.invoice_date, l.created_at::date)) AS age_days,
           u.abbreviation AS unit
    FROM bal
    JOIN inventory_lots l ON l.id = bal.lot_id
    JOIN products p ON p.id = l.product_id
    LEFT JOIN product_variants v ON v.id = l.variant_id
    LEFT JOIN warehouses w ON w.id = bal.warehouse_id
    LEFT JOIN warehouse_locations loc ON loc.id = l.location_id
    LEFT JOIN vendors ven ON ven.id = l.supplier_id
    LEFT JOIN units u ON u.id = p.unit_id
    LEFT JOIN res ON res.inventory_lot_id = l.id AND res.warehouse_id = bal.warehouse_id
    WHERE l.company_id = :c
"""


# Stock booked before every receipt opened a batch: one row per item and
# warehouse, valued at the average of those receipts (the oldest FIFO layer).
_UNTRACKED_SQL = """
    SELECT NULL::uuid AS id, 'Older stock' AS lot_number, p.product_type AS material_type, t.product_id,
           p.name AS product_name, p.code AS product_code, t.variant_id, v.sku, t.warehouse_id, w.name AS warehouse_name,
           NULL AS location_name, 'before batches' AS source_type, NULL::uuid AS source_id, NULL::uuid AS supplier_id,
           NULL AS supplier_name, NULL AS invoice_number, NULL AS supplier_batch_no,
           MIN(t.transaction_date) AS received_date, NULL::date AS manufactured_date, NULL AS colour, p.gsm,
           v.dia, NULL AS yarn_count, p.construction AS knit_type, p.fabric_composition AS composition, p.fabric_type,
           'passed' AS quality_status, 0 AS rejected_qty,
           ROUND(SUM(CASE WHEN t.direction = 1 THEN t.quantity * t.unit_cost END)
                 / NULLIF(SUM(CASE WHEN t.direction = 1 THEN t.quantity END), 0), 4) AS unit_cost,
           SUM(CASE WHEN t.direction = 1 THEN t.quantity ELSE 0 END) AS received,
           SUM(CASE WHEN t.direction = -1 AND t.reference_type IN ('material_issue', 'fabric_production') THEN t.quantity ELSE 0 END) AS issued,
           SUM(t.quantity * t.direction) AS on_hand, 0 AS reserved, SUM(t.quantity * t.direction) AS available,
           ROUND(SUM(t.quantity * t.direction) * COALESCE(SUM(CASE WHEN t.direction = 1 THEN t.quantity * t.unit_cost END)
                 / NULLIF(SUM(CASE WHEN t.direction = 1 THEN t.quantity END), 0), 0), 2) AS value,
           GREATEST(0, (now() AT TIME ZONE 'Asia/Kolkata')::date - MIN(t.transaction_date)) AS age_days, u.abbreviation AS unit
    FROM inventory_transactions t
    JOIN products p ON p.id = t.product_id
    LEFT JOIN product_variants v ON v.id = t.variant_id
    LEFT JOIN warehouses w ON w.id = t.warehouse_id
    LEFT JOIN units u ON u.id = p.unit_id
    WHERE t.company_id = :c AND t.lot_id IS NULL
"""
_UNTRACKED_GROUP = " GROUP BY p.product_type, t.product_id, p.name, p.code, t.variant_id, v.sku, t.warehouse_id, w.name, p.gsm, v.dia, p.construction, p.fabric_composition, p.fabric_type, u.abbreviation HAVING SUM(t.quantity * t.direction) > 0"


@router.get("/batches")
async def list_batches(
    db: DBSession, user: AuthUser, material_type: str | None = "fabric", product_id: UUID | None = None,
    warehouse_id: UUID | None = None, colour: str | None = None, gsm: Decimal | None = None,
    count: str | None = None, fabric_type: str | None = None, q: str | None = None, in_stock: bool = True,
):
    """Stock by batch and warehouse, oldest first (FIFO order)."""
    user.require("inventory.view")
    sql, params = _BATCH_SQL, {"c": str(user.company_id)}
    older = _UNTRACKED_SQL
    if material_type:
        sql += " AND p.product_type = :mt"; older += " AND p.product_type = :mt"; params["mt"] = material_type
    if product_id:
        sql += " AND l.product_id = :p"; older += " AND t.product_id = :p"; params["p"] = str(product_id)
    if warehouse_id:
        sql += " AND bal.warehouse_id = :w"; older += " AND t.warehouse_id = :w"; params["w"] = str(warehouse_id)
    if colour:
        sql += " AND l.colour ILIKE :col"; older += " AND false"; params["col"] = f"%{colour}%"
    if gsm is not None:
        sql += " AND l.gsm = :gsm"; older += " AND p.gsm = :gsm"; params["gsm"] = gsm
    if count:
        sql += " AND (l.yarn_count ILIKE :cnt OR p.name ILIKE :cnt)"; older += " AND p.name ILIKE :cnt"; params["cnt"] = f"%{count}%"
    if fabric_type:
        sql += " AND (p.fabric_type ILIKE :ft OR l.construction ILIKE :ft)"; older += " AND p.fabric_type ILIKE :ft"; params["ft"] = f"%{fabric_type}%"
    if q:
        sql += " AND (p.name ILIKE :q OR p.code ILIKE :q OR l.lot_number ILIKE :q OR v.sku ILIKE :q OR l.supplier_batch_no ILIKE :q)"
        older += " AND (p.name ILIKE :q OR p.code ILIKE :q OR v.sku ILIKE :q)"
        params["q"] = f"%{q}%"
    if in_stock:
        sql += " AND bal.on_hand > 0"
    sql = f"SELECT * FROM (({sql}) UNION ALL ({older}{_UNTRACKED_GROUP})) x ORDER BY product_name, sku NULLS FIRST, received_date, lot_number"
    rows = (await db.execute(text(sql), params)).mappings().all()
    return ApiResponse(success=True, data=[dict(r) for r in rows])


@router.get("/stock-by-sku")
async def stock_by_sku(db: DBSession, user: AuthUser, material_type: str = "fabric", warehouse_id: UUID | None = None):
    """Each SKU's batches rolled up: on hand, reserved, available, FIFO value
    (every batch at its own cost) and the age of its oldest batch."""
    user.require("inventory.view")
    sql = f"""
        SELECT product_id, product_name, product_code, variant_id, sku, unit,
               COUNT(*) AS batches, SUM(on_hand) AS on_hand, SUM(reserved) AS reserved, SUM(available) AS available,
               SUM(value) AS fifo_value, ROUND(SUM(value) / NULLIF(SUM(on_hand), 0), 4) AS avg_cost,
               MAX(age_days) AS oldest_age_days, STRING_AGG(DISTINCT warehouse_name, ', ') AS warehouses
        FROM (({_BATCH_SQL} AND p.product_type = :mt {"AND bal.warehouse_id = :w" if warehouse_id else ""} AND bal.on_hand > 0)
              UNION ALL ({_UNTRACKED_SQL} AND p.product_type = :mt {"AND t.warehouse_id = :w" if warehouse_id else ""}{_UNTRACKED_GROUP})) b
        GROUP BY product_id, product_name, product_code, variant_id, sku, unit
        ORDER BY product_name, sku NULLS FIRST
    """
    params = {"c": str(user.company_id), "mt": material_type}
    if warehouse_id:
        params["w"] = str(warehouse_id)
    rows = (await db.execute(text(sql), params)).mappings().all()
    return ApiResponse(success=True, data=[dict(r) for r in rows])


@router.get("/fifo-sources")
async def fifo_sources(product_id: UUID, warehouse_id: UUID, db: DBSession, user: AuthUser, variant_id: UUID | None = None):
    """What can be issued, in the order FIFO takes it, with each batch's cost."""
    user.require("inventory.view")
    layers = await InventoryService(db).fifo_layers(user.company_id, product_id, warehouse_id, variant_id)
    batch_ids = [lid for lid, _, _ in layers if lid]
    info = {}
    if batch_ids:
        for r in (await db.execute(text("""
            SELECT l.id, l.lot_number, l.supplier_batch_no, l.colour, l.gsm, l.diameter_inches AS dia, l.source_type,
                   v.sku, COALESCE(l.received_date, l.invoice_date, l.created_at::date) AS received_date
            FROM inventory_lots l LEFT JOIN product_variants v ON v.id = l.variant_id WHERE l.id = ANY(:ids)
        """), {"ids": batch_ids})).mappings():
            info[r["id"]] = dict(r)
    return ApiResponse(success=True, data=[{
        "inventory_lot_id": lid, "lot_number": info.get(lid, {}).get("lot_number") if lid else None,
        "label": info.get(lid, {}).get("lot_number") if lid else "Older stock (before batches)",
        **{k: v for k, v in info.get(lid, {}).items() if k != "id"},
        "unit_cost": cost, "available": qty,
    } for lid, cost, qty in layers])


@router.get("/batches/{lot_id}")
async def batch_detail(lot_id: UUID, db: DBSession, user: AuthUser):
    """A batch with every stock movement and where it came from / went."""
    user.require("inventory.view")
    rows = (await db.execute(text(_BATCH_SQL + " AND l.id = :l"), {"c": str(user.company_id), "l": str(lot_id)})).mappings().all()
    lot = (await db.execute(select(InventoryLot).where(InventoryLot.id == lot_id, InventoryLot.company_id == user.company_id))).scalar_one_or_none()
    if not lot:
        raise HTTPException(404, "Batch not found")
    ledger = (await db.execute(text("""
        SELECT t.id, t.transaction_date, t.transaction_type, t.reference_type, t.reference_id, t.direction,
               t.quantity, t.unit_cost, t.total_cost, w.name AS warehouse_name, t.notes, t.created_at,
               COALESCE(mi.issue_number, fp.production_number, pe.entry_number, fd.dyeing_number) AS reference_number,
               pl.lot_number AS production_lot_number, pl.id AS production_lot_id
        FROM inventory_transactions t
        LEFT JOIN warehouses w ON w.id = t.warehouse_id
        LEFT JOIN material_issues mi ON t.reference_type = 'material_issue' AND mi.id = t.reference_id
        LEFT JOIN production_lots pl ON pl.id = mi.production_lot_id
        LEFT JOIN fabric_productions fp ON t.reference_type IN ('fabric_production', 'fabric_production_return') AND fp.id = t.reference_id
        LEFT JOIN purchase_entries pe ON t.reference_type = 'purchase_entry' AND pe.id = t.reference_id
        LEFT JOIN fabric_dyeings fd ON t.reference_type = 'fabric_dyeing' AND fd.id = t.reference_id
        WHERE t.lot_id = :l ORDER BY t.transaction_date, t.created_at
    """), {"l": str(lot_id)})).mappings().all()

    source: dict = {"type": lot.source_type}
    if lot.source_type == "production" and lot.source_id:
        fp = (await db.execute(text("SELECT id, production_number FROM fabric_productions WHERE id = :i"), {"i": str(lot.source_id)})).mappings().first()
        yarns = (await db.execute(text("""
            SELECT i.inventory_lot_id, l.lot_number, p.name AS yarn_name, SUM(i.quantity - i.returned_qty) AS quantity,
                   i.unit_cost, ven.name AS supplier_name
            FROM fabric_production_inputs i JOIN products p ON p.id = i.product_id
            LEFT JOIN inventory_lots l ON l.id = i.inventory_lot_id LEFT JOIN vendors ven ON ven.id = l.supplier_id
            WHERE i.production_id = :i GROUP BY i.inventory_lot_id, l.lot_number, p.name, i.unit_cost, ven.name
        """), {"i": str(lot.source_id)})).mappings().all()
        source.update({"production": dict(fp) if fp else None, "yarn_batches": [dict(y) for y in yarns]})
    elif lot.source_type == "purchase" and lot.source_id:
        pe = (await db.execute(text("""
            SELECT pe.id, pe.entry_number, pe.entry_date, po.po_number, ven.name AS supplier_name
            FROM purchase_entries pe LEFT JOIN purchase_orders po ON po.id = pe.purchase_order_id
            LEFT JOIN vendors ven ON ven.id = pe.vendor_id WHERE pe.id = :i
        """), {"i": str(lot.source_id)})).mappings().first()
        source["purchase"] = dict(pe) if pe else None
    used_in = (await db.execute(text("""
        SELECT pl.id AS production_lot_id, pl.lot_number, SUM(t.quantity) AS quantity, SUM(t.total_cost) AS cost
        FROM inventory_transactions t JOIN material_issues mi ON mi.id = t.reference_id
        JOIN production_lots pl ON pl.id = mi.production_lot_id
        WHERE t.lot_id = :l AND t.reference_type = 'material_issue' AND t.direction = -1
        GROUP BY pl.id, pl.lot_number
    """), {"l": str(lot_id)})).mappings().all()
    made_into = (await db.execute(text("""
        SELECT fp.id, fp.production_number, SUM(i.quantity - i.returned_qty) AS quantity, fp.output_lot_id, ol.lot_number AS output_lot_number
        FROM fabric_production_inputs i JOIN fabric_productions fp ON fp.id = i.production_id
        LEFT JOIN inventory_lots ol ON ol.id = fp.output_lot_id
        WHERE i.inventory_lot_id = :l GROUP BY fp.id, fp.production_number, fp.output_lot_id, ol.lot_number
    """), {"l": str(lot_id)})).mappings().all()
    reservations = (await db.execute(text("""
        SELECT a.id, pl.lot_number, a.quantity, a.issued_qty, a.status, w.name AS warehouse_name
        FROM lot_material_allocations a JOIN production_lots pl ON pl.id = a.production_lot_id
        LEFT JOIN warehouses w ON w.id = a.warehouse_id WHERE a.inventory_lot_id = :l ORDER BY a.created_at
    """), {"l": str(lot_id)})).mappings().all()
    return ApiResponse(success=True, data={
        "batch": {"id": lot.id, "lot_number": lot.lot_number, "unit_cost": lot.unit_cost, "material_type": lot.material_type,
                  "source_type": lot.source_type, "quality_status": lot.quality_status, "rejected_qty": lot.rejected_qty},
        "stock": [dict(r) for r in rows], "ledger": [dict(r) for r in ledger], "source": source,
        "used_in_lots": [dict(r) for r in used_in], "made_into": [dict(r) for r in made_into],
        "reservations": [dict(r) for r in reservations],
    })


# ── Reports ─────────────────────────────────────────────────────────────────

@router.get("/fabric-reports")
async def list_fabric_reports(user: AuthUser):
    user.require("inventory.view")
    from app.services.fabric_reports import REPORTS
    return ApiResponse(success=True, data=[{"key": k, **v} for k, v in REPORTS.items()])


@router.get("/fabric-reports/{key}")
async def run_fabric_report(key: str, db: DBSession, user: AuthUser, from_date: date | None = None,
                            to_date: date | None = None, format: str = "json"):
    """One yarn / fabric report as JSON, Excel (format=xlsx) or PDF (format=pdf)."""
    user.require("inventory.view")
    from fastapi.responses import Response
    from app.models.company import Company
    from app.services.fabric_reports import REPORTS, FabricReports
    from app.services.retail_reports import default_range, to_pdf, to_xlsx
    start, end = default_range(from_date, to_date)
    try:
        report = await FabricReports(db).run(key, user.company_id, start, end)
    except BusinessRulesError as e:
        _fail(e)
    subtitle = "As of " + date.today().strftime("%d %b %Y") if REPORTS[key].get("as_of") else f"{start:%d %b %Y} – {end:%d %b %Y}"
    filename = f"{report['title'].replace(' ', '_').replace('&', 'and')}_{start:%Y%m%d}-{end:%Y%m%d}"
    if format == "xlsx":
        return Response(content=to_xlsx(report, subtitle),
                        media_type="application/vnd.openxmlformats-officedocument.spreadsheetml.sheet",
                        headers={"Content-Disposition": f'attachment; filename="{filename}.xlsx"'})
    if format == "pdf":
        company = (await db.execute(select(Company.name).where(Company.id == user.company_id))).scalar_one_or_none()
        return Response(content=to_pdf(report, subtitle, company), media_type="application/pdf",
                        headers={"Content-Disposition": f'attachment; filename="{filename}.pdf"'})
    return ApiResponse(success=True, data={**report, "subtitle": subtitle, "from_date": start, "to_date": end})
