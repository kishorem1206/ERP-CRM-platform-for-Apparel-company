"""Yarn to Fabric Production, and batch-level stock (fabric / yarn / trims):
stock by batch and by SKU with reserved / available / FIFO value / age, a
batch's ledger, and its traceability (supplier or the yarn batches it was
made from, and the garment lots that used it)."""
from datetime import date, timedelta
from types import SimpleNamespace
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
from app.services.stock_references import attach_references
from app.utils.search import like_contains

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


# Staged workflow (picked by Style code)

class StyleFabricPick(BaseModel):
    style_fabric_id: UUID | None = None
    product_id: UUID | None = None          # else the style fabric's own fabric
    planned_qty: Decimal | None = Field(None, gt=0)


class StagedCreate(BaseModel):
    style_id: UUID
    fabrics: list[StyleFabricPick] = Field(..., min_length=1)
    output_warehouse_id: UUID | None = None
    notes: str | None = None


class FabricRowUpdate(BaseModel):
    planned_qty: Decimal | None = Field(None, gt=0)
    gsm: Decimal | None = Field(None, gt=0)
    knit_dia: Decimal | None = Field(None, gt=0)
    finish_dia: Decimal | None = Field(None, gt=0)
    notes: str | None = None


class PoYarnIn(BaseModel):
    purchase_order_id: UUID
    po_item_id: UUID
    quantity: Decimal = Field(..., gt=0)
    delivered_to_vendor_id: UUID | None = None
    delivery_date: date | None = None
    notes: str | None = None


class KnittingIn(BaseModel):
    production_fabric_id: UUID
    vendor_id: UUID | None = None
    entry_date: date | None = None
    texture: str | None = Field(None, max_length=100)
    loop_length: str | None = Field(None, max_length=50)
    gsm: Decimal | None = Field(None, gt=0)
    dia: Decimal | None = Field(None, gt=0)
    yarn_kg: Decimal | None = Field(None, ge=0)
    greige_kg: Decimal = Field(..., gt=0)
    rate: Decimal | None = Field(None, ge=0)
    cost: Decimal | None = Field(None, ge=0)
    notes: str | None = None


class KnittingUpdate(BaseModel):
    production_fabric_id: UUID | None = None
    vendor_id: UUID | None = None
    entry_date: date | None = None
    texture: str | None = Field(None, max_length=100)
    loop_length: str | None = Field(None, max_length=50)
    gsm: Decimal | None = Field(None, gt=0)
    dia: Decimal | None = Field(None, gt=0)
    yarn_kg: Decimal | None = Field(None, ge=0)
    greige_kg: Decimal | None = Field(None, gt=0)
    rate: Decimal | None = Field(None, ge=0)
    cost: Decimal | None = Field(None, ge=0)
    notes: str | None = None


class DyeingIn(BaseModel):
    production_fabric_id: UUID
    colour_id: UUID
    dia: Decimal | None = Field(None, gt=0)
    vendor_id: UUID | None = None
    sent_date: date | None = None
    received_date: date | None = None
    input_kg: Decimal = Field(..., gt=0)
    output_kg: Decimal | None = Field(None, ge=0)
    rate: Decimal | None = Field(None, ge=0)
    cost: Decimal | None = Field(None, ge=0)
    notes: str | None = None


class DyeingUpdate(BaseModel):
    production_fabric_id: UUID | None = None
    colour_id: UUID | None = None
    dia: Decimal | None = Field(None, gt=0)
    vendor_id: UUID | None = None
    sent_date: date | None = None
    received_date: date | None = None
    input_kg: Decimal | None = Field(None, gt=0)
    output_kg: Decimal | None = Field(None, ge=0)
    rate: Decimal | None = Field(None, ge=0)
    cost: Decimal | None = Field(None, ge=0)
    notes: str | None = None


class ExtraRollIn(BaseModel):
    warehouse_id: UUID
    product_id: UUID
    variant_id: UUID | None = None
    inventory_lot_id: UUID | None = None    # a particular batch; else oldest first
    quantity: Decimal = Field(..., gt=0)
    issue_date: date | None = None


class CompactingIn(BaseModel):
    dyeing_line_id: UUID
    vendor_id: UUID | None = None
    sent_date: date | None = None
    received_date: date | None = None
    sent_kg: Decimal = Field(..., gt=0)
    received_kg: Decimal | None = Field(None, ge=0)
    rate: Decimal | None = Field(None, ge=0)
    cost: Decimal | None = Field(None, ge=0)
    notes: str | None = None


class CompactingUpdate(BaseModel):
    vendor_id: UUID | None = None
    sent_date: date | None = None
    received_date: date | None = None
    sent_kg: Decimal | None = Field(None, gt=0)
    received_kg: Decimal | None = Field(None, ge=0)
    rate: Decimal | None = Field(None, ge=0)
    cost: Decimal | None = Field(None, ge=0)
    notes: str | None = None


class ReceiveLine(BaseModel):
    dyeing_line_id: UUID
    received_kg: Decimal = Field(..., gt=0)


class FabricReceive(BaseModel):
    warehouse_id: UUID | None = None
    location_id: UUID | None = None
    receipt_date: date | None = None
    notes: str | None = None
    lines: list[ReceiveLine] = Field(..., min_length=1)


# ── Output ──────────────────────────────────────────────────────────────────

async def _vendors_with_address(db, ids) -> dict:
    from app.services.fabric_stages import vendor_address
    ids = {i for i in ids if i}
    if not ids:
        return {}
    rows = (await db.execute(select(Vendor).where(Vendor.id.in_(ids)))).scalars().all()
    return {v.id: {"name": v.name, "address": vendor_address(v)} for v in rows}


async def _staged_detail(db, r: FabricProduction) -> dict:
    from app.models.master import Colour
    from app.models.production import Style
    from app.models.purchase import PurchaseOrder
    from app.services.fabric_stages import FabricStageService
    svc = FabricStageService(db)
    vendor_ids = [k.vendor_id for k in r.knitting] + [d.vendor_id for d in r.dyeing_lines] + \
                 [c.vendor_id for c in r.compacting] + [y.delivered_to_vendor_id for y in r.po_yarns]
    vendors = await _vendors_with_address(db, vendor_ids)
    products = await _names(db, Product, [f.product_id for f in r.fabrics] + [y.product_id for y in r.po_yarns] + [x.product_id for x in r.extra_rolls])
    codes = dict((await db.execute(select(Product.id, Product.code).where(Product.id.in_([f.product_id for f in r.fabrics] or [None])))).all())
    batches = await _names(db, InventoryLot, [x.inventory_lot_id for x in r.extra_rolls] + [ln.inventory_lot_id for rc in r.receipts for ln in rc.lines])
    whs = await _names(db, Warehouse, [x.warehouse_id for x in r.extra_rolls] + [rc.warehouse_id for rc in r.receipts])
    pos = dict((await db.execute(select(PurchaseOrder.id, PurchaseOrder.po_number).where(
        PurchaseOrder.id.in_([y.purchase_order_id for y in r.po_yarns] or [None])))).all())
    style = (await db.execute(select(Style.code, Style.name).where(Style.id == r.style_id))).first() if r.style_id else None
    vids = [ln.variant_id for rc in r.receipts for ln in rc.lines if ln.variant_id]
    skus = dict((await db.execute(text("SELECT id, sku FROM product_variants WHERE id = ANY(:ids)"), {"ids": vids})).all()) if vids else {}
    fabric_name = {f.id: products.get(f.product_id) for f in r.fabrics}
    received_by_line = {ln.dyeing_line_id: (rc, ln) for rc in r.receipts for ln in rc.lines}

    def vend(vid):
        v = vendors.get(vid) or {}
        return {"vendor_id": vid, "vendor_name": v.get("name"), "vendor_address": v.get("address")}

    fabrics = []
    for f in r.fabrics:
        knit = [k for k in r.knitting if k.production_fabric_id == f.id]
        dyed = [d for d in r.dyeing_lines if d.production_fabric_id == f.id]
        greige = sum((k.greige_kg for k in knit), Decimal("0"))
        sent = sum((d.input_kg for d in dyed), Decimal("0"))
        fabrics.append({
            "id": f.id, "seq": f.seq, "style_fabric_id": f.style_fabric_id, "product_id": f.product_id,
            "product_name": products.get(f.product_id), "product_code": codes.get(f.product_id),
            "planned_qty": f.planned_qty, "gsm": f.gsm, "knit_dia": f.knit_dia, "finish_dia": f.finish_dia, "notes": f.notes,
            "greige_kg": greige, "sent_to_dyeing_kg": sent, "greige_balance_kg": greige - sent,
        })

    lines = []
    for d in r.dyeing_lines:
        cost = svc.line_cost(r, d)
        rc_ln = received_by_line.get(d.id)
        lines.append({
            "id": d.id, "production_fabric_id": d.production_fabric_id, "fabric_name": fabric_name.get(d.production_fabric_id),
            "colour_id": d.colour_id, "colour": d.colour, "dia": d.dia, **vend(d.vendor_id),
            "sent_date": d.sent_date, "received_date": d.received_date, "input_kg": d.input_kg, "output_kg": d.output_kg,
            "dyeing_loss_kg": (d.input_kg - d.output_kg) if d.output_kg is not None else None,
            "rate": d.rate, "cost": d.cost, "notes": d.notes,
            "extra_rolls": [{
                "id": x.id, "product_name": products.get(x.product_id), "lot_number": batches.get(x.inventory_lot_id),
                "warehouse_name": whs.get(x.warehouse_id), "quantity": x.quantity, "unit_cost": x.unit_cost,
                "total_cost": x.total_cost, "issue_date": x.issue_date,
            } for x in r.extra_rolls if x.dyeing_line_id == d.id],
            "compacting": [{
                "id": c.id, **vend(c.vendor_id), "sent_date": c.sent_date, "received_date": c.received_date,
                "sent_kg": c.sent_kg, "received_kg": c.received_kg,
                "wastage_kg": (c.sent_kg - c.received_kg) if c.received_kg is not None else None,
                "rate": c.rate, "cost": c.cost, "notes": c.notes,
                "status": "received" if c.received_kg is not None else "at_compacting",
            } for c in r.compacting if c.dyeing_line_id == d.id],
            "cost_breakup": cost,
            "status": "received" if rc_ln else ("at_compacting" if cost["compacting_pending"] else
                      ("ready" if cost["ready_kg"] is not None else "at_dyeing")),
            "grn_number": rc_ln[0].grn_number if rc_ln else None, "received_kg": rc_ln[1].received_kg if rc_ln else None,
            "unit_cost": rc_ln[1].unit_cost if rc_ln else None,
        })

    yarn_pool = svc.yarn_pool(r)
    knit_pool = svc.knitting_pool(r)
    received_lines = [ln for rc in r.receipts for ln in rc.lines]
    return {
        "style_code": style[0] if style else None, "style_name": style[1] if style else None,
        "fabrics": fabrics,
        "po_yarns": [{
            "id": y.id, "purchase_order_id": y.purchase_order_id, "po_number": pos.get(y.purchase_order_id),
            "po_item_id": y.po_item_id, "product_id": y.product_id, "product_name": products.get(y.product_id),
            "delivered_to_vendor_id": y.delivered_to_vendor_id, "delivered_to_name": (vendors.get(y.delivered_to_vendor_id) or {}).get("name"),
            "delivered_to_address": (vendors.get(y.delivered_to_vendor_id) or {}).get("address"),
            "quantity": y.quantity, "unit_cost": y.unit_cost, "total_cost": y.total_cost, "delivery_date": y.delivery_date, "notes": y.notes,
        } for y in r.po_yarns],
        "knitting": [{
            "id": k.id, "production_fabric_id": k.production_fabric_id, "fabric_name": fabric_name.get(k.production_fabric_id),
            **vend(k.vendor_id), "entry_date": k.entry_date, "texture": k.texture, "loop_length": k.loop_length,
            "gsm": k.gsm, "dia": k.dia, "yarn_kg": k.yarn_kg, "greige_kg": k.greige_kg,
            "knitting_loss_kg": (k.yarn_kg - k.greige_kg) if k.yarn_kg is not None else None,
            "rate": k.rate, "cost": k.cost, "notes": k.notes,
        } for k in r.knitting],
        "dyeing_lines": lines,
        "receipts": [{
            "id": rc.id, "grn_number": rc.grn_number, "receipt_date": rc.receipt_date, "warehouse_id": rc.warehouse_id,
            "warehouse_name": whs.get(rc.warehouse_id), "notes": rc.notes,
            "lines": [{
                "id": ln.id, "dyeing_line_id": ln.dyeing_line_id, "product_name": products.get(ln.product_id),
                "sku": skus.get(ln.variant_id), "received_kg": ln.received_kg, "yarn_cost": ln.yarn_cost,
                "knitting_cost": ln.knitting_cost, "dyeing_cost": ln.dyeing_cost, "extra_roll_cost": ln.extra_roll_cost,
                "compacting_cost": ln.compacting_cost, "total_cost": ln.total_cost, "unit_cost": ln.unit_cost,
                "inventory_lot_id": ln.inventory_lot_id, "lot_number": batches.get(ln.inventory_lot_id),
            } for ln in rc.lines],
        } for rc in r.receipts],
        "totals": {
            "warehouse_yarn_kg": svc.yarn_net_qty(r), "warehouse_yarn_cost": svc.yarn_cost(r),
            "po_yarn_kg": sum((y.quantity for y in r.po_yarns), Decimal("0")), "po_yarn_cost": svc.po_yarn_cost(r),
            "yarn_cost": yarn_pool, "knitting_cost": knit_pool,
            "greige_kg": sum((k.greige_kg for k in r.knitting), Decimal("0")),
            "sent_to_dyeing_kg": sum((d.input_kg for d in r.dyeing_lines), Decimal("0")),
            "dyeing_cost": sum((d.cost or 0 for d in r.dyeing_lines), Decimal("0")),
            "extra_roll_kg": sum((x.quantity for x in r.extra_rolls), Decimal("0")),
            "extra_roll_cost": sum((x.total_cost for x in r.extra_rolls), Decimal("0")),
            "compacting_cost": sum((c.cost or 0 for c in r.compacting), Decimal("0")),
            "compacting_wastage_kg": sum((c.sent_kg - c.received_kg for c in r.compacting if c.received_kg is not None), Decimal("0")),
            "received_kg": sum((ln.received_kg for ln in received_lines), Decimal("0")),
            "received_cost": sum((ln.total_cost for ln in received_lines), Decimal("0")),
            # Yarn and knitting not yet carried into received fabric (colours still to come).
            "yarn_knitting_not_received": yarn_pool + knit_pool - sum((ln.yarn_cost + ln.knitting_cost for ln in received_lines), Decimal("0")),
        },
    }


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
    style_ids = {r.style_id for r in rows if r.style_id}
    styles = {}
    if style_ids:
        styles = {i: (c, n) for i, c, n in (await db.execute(text("SELECT id, code, name FROM styles WHERE id = ANY(:ids)"), {"ids": list(style_ids)})).all()}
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
            "workflow": r.workflow, "style_id": r.style_id,
            "style_code": (styles.get(r.style_id) or (None, None))[0], "style_name": (styles.get(r.style_id) or (None, None))[1],
            "stage_summary": ({
                "fabrics": len(r.fabrics), "knitting": len(r.knitting), "colours": len(r.dyeing_lines),
                "received": sum(len(rc.lines) for rc in r.receipts),
            } if r.workflow == "staged" else None),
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
            if r.workflow == "staged":
                item.update(await _staged_detail(db, r))
        out.append(item)
    return out


async def _one(db, svc, prod) -> dict:
    await db.refresh(prod, ["inputs", "processes", "yarn_plans", "fabrics", "po_yarns", "knitting",
                            "dyeing_lines", "extra_rolls", "compacting", "receipts"])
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
    staged = (await db.execute(select(FabricProduction.workflow).where(
        FabricProduction.id == production_id, FabricProduction.company_id == user.company_id))).scalar_one_or_none() == "staged"
    if staged:
        return await _stage(db, user, lambda s: s.cancel_staged(production_id, user.company_id, user.user_id),
                            "Cancelled; yarn and extra rolls returned to their batches")
    return await _act(db, user, lambda s: s.cancel(production_id, user.company_id, user.user_id), production_id,
                      "Cancelled; yarn returned to its batches")


# ── Staged workflow: Style code -> knitting -> dyeing -> compacting -> GRN ──

async def _stage(db, user, fn, message=None, perm="production.create"):
    from app.services.fabric_stages import FabricStageService
    user.require(perm)
    svc = FabricStageService(db)
    try:
        prod = await fn(svc)
    except BusinessRulesError as e:
        _fail(e)
    return ApiResponse(success=True, data=await _one(db, svc, prod), message=message)


@production_router.get("/fabric-stages/style-requirements/{style_id}")
async def style_fabric_requirements(style_id: UUID, db: DBSession, user: AuthUser):
    """The fabrics a style needs (from Style creation), with their yarn blend."""
    from app.services.fabric_stages import FabricStageService
    user.require("production.view")
    try:
        data = await FabricStageService(db).style_requirements(style_id, user.company_id)
    except BusinessRulesError as e:
        _fail(e)
    return ApiResponse(success=True, data=data)


@production_router.get("/fabric-stages/yarn-po-items")
async def yarn_po_items(db: DBSession, user: AuthUser):
    """Yarn lines of purchase orders, for yarn delivered straight to the knitter."""
    from app.services.fabric_stages import FabricStageService
    user.require("production.view")
    return ApiResponse(success=True, data=await FabricStageService(db).yarn_po_items(user.company_id))


@production_router.post("/fabric-productions/from-style", status_code=201)
async def create_from_style(body: StagedCreate, db: DBSession, user: AuthUser):
    async def go(s):
        return await s.create_from_style(body, user.company_id, user.user_id)
    return await _stage(db, user, go, "Fabric production created")


@production_router.post("/fabric-productions/{production_id}/fabrics", status_code=201)
async def add_fabric(production_id: UUID, body: StyleFabricPick, db: DBSession, user: AuthUser):
    return await _stage(db, user, lambda s: s.add_fabric(production_id, body, user.company_id), "Fabric added")


@production_router.patch("/fabric-productions/fabrics/{fabric_id}")
async def update_fabric(fabric_id: UUID, body: FabricRowUpdate, db: DBSession, user: AuthUser):
    return await _stage(db, user, lambda s: s.update_fabric(fabric_id, body, user.company_id), "Saved")


@production_router.delete("/fabric-productions/fabrics/{fabric_id}")
async def delete_fabric(fabric_id: UUID, db: DBSession, user: AuthUser):
    return await _stage(db, user, lambda s: s.delete_fabric(fabric_id, user.company_id), "Fabric removed")


@production_router.post("/fabric-productions/{production_id}/po-yarns", status_code=201)
async def add_po_yarn(production_id: UUID, body: PoYarnIn, db: DBSession, user: AuthUser):
    return await _stage(db, user, lambda s: s.add_po_yarn(production_id, body, user.company_id), "PO yarn recorded")


@production_router.delete("/fabric-productions/po-yarns/{row_id}")
async def delete_po_yarn(row_id: UUID, db: DBSession, user: AuthUser):
    return await _stage(db, user, lambda s: s.delete_po_yarn(row_id, user.company_id), "Removed")


@production_router.post("/fabric-productions/{production_id}/knitting", status_code=201)
async def add_knitting(production_id: UUID, body: KnittingIn, db: DBSession, user: AuthUser):
    return await _stage(db, user, lambda s: s.add_knitting(production_id, body, user.company_id), "Knitting recorded")


@production_router.patch("/fabric-productions/knitting/{row_id}")
async def update_knitting(row_id: UUID, body: KnittingUpdate, db: DBSession, user: AuthUser):
    return await _stage(db, user, lambda s: s.update_knitting(row_id, body, user.company_id), "Saved")


@production_router.delete("/fabric-productions/knitting/{row_id}")
async def delete_knitting(row_id: UUID, db: DBSession, user: AuthUser):
    return await _stage(db, user, lambda s: s.delete_knitting(row_id, user.company_id), "Removed")


@production_router.post("/fabric-productions/{production_id}/dyeing", status_code=201)
async def add_dyeing(production_id: UUID, body: DyeingIn, db: DBSession, user: AuthUser):
    return await _stage(db, user, lambda s: s.add_dyeing_line(production_id, body, user.company_id), "Sent for dyeing")


@production_router.patch("/fabric-productions/dyeing/{line_id}")
async def update_dyeing(line_id: UUID, body: DyeingUpdate, db: DBSession, user: AuthUser):
    return await _stage(db, user, lambda s: s.update_dyeing_line(line_id, body, user.company_id), "Saved")


@production_router.delete("/fabric-productions/dyeing/{line_id}")
async def delete_dyeing(line_id: UUID, db: DBSession, user: AuthUser):
    return await _stage(db, user, lambda s: s.delete_dyeing_line(line_id, user.company_id), "Removed")


@production_router.post("/fabric-productions/dyeing/{line_id}/extra-rolls", status_code=201)
async def issue_extra_rolls(line_id: UUID, body: ExtraRollIn, db: DBSession, user: AuthUser):
    return await _stage(db, user, lambda s: s.issue_extra_roll(line_id, body, user.company_id, user.user_id),
                        "Extra rolls issued from stock")


@production_router.post("/fabric-productions/{production_id}/compacting", status_code=201)
async def add_compacting(production_id: UUID, body: CompactingIn, db: DBSession, user: AuthUser):
    return await _stage(db, user, lambda s: s.add_compacting(production_id, body, user.company_id), "Sent for compacting")


@production_router.patch("/fabric-productions/compacting/{row_id}")
async def update_compacting(row_id: UUID, body: CompactingUpdate, db: DBSession, user: AuthUser):
    return await _stage(db, user, lambda s: s.update_compacting(row_id, body, user.company_id), "Saved")


@production_router.delete("/fabric-productions/compacting/{row_id}")
async def delete_compacting(row_id: UUID, db: DBSession, user: AuthUser):
    return await _stage(db, user, lambda s: s.delete_compacting(row_id, user.company_id), "Removed")


@production_router.post("/fabric-productions/{production_id}/receive")
async def receive_fabric(production_id: UUID, body: FabricReceive, db: DBSession, user: AuthUser):
    return await _stage(db, user, lambda s: s.receive(production_id, body, user.company_id, user.user_id),
                        "Fabric GRN saved; fabric is in stock")


@production_router.post("/fabric-productions/{production_id}/close")
async def close_production(production_id: UUID, db: DBSession, user: AuthUser):
    return await _stage(db, user, lambda s: s.close(production_id, user.company_id), "Production closed")


# ── Batch stock ─────────────────────────────────────────────────────────────

_BATCH_SQL = """
    WITH bal AS (
        SELECT t.lot_id, t.warehouse_id,
               (array_agg(t.product_id))[1] AS product_id, (array_agg(t.variant_id))[1] AS variant_id,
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
    SELECT l.id, l.lot_number, l.material_type, p.id AS product_id, p.name AS product_name, p.code AS product_code,
           v.id AS variant_id, v.sku, bal.warehouse_id, w.name AS warehouse_name, loc.name AS location_name,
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
    JOIN products p ON p.id = COALESCE(l.product_id, bal.product_id)
    LEFT JOIN product_variants v ON v.id = CASE WHEN l.product_id IS NULL THEN bal.variant_id ELSE l.variant_id END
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


_COST_KEYS = ("unit_cost", "value", "fifo_value", "avg_cost", "total_cost", "cost")


def _hide_costs(rows: list[dict], user) -> list[dict]:
    """Costs and values only for users with inventory.value, as on Stock
    Balance and the Transaction Log."""
    if user.has_permission("inventory.value"):
        return rows
    return [{k: (None if k in _COST_KEYS else v) for k, v in r.items()} for r in rows]


@router.get("/batches")
async def list_batches(
    db: DBSession, user: AuthUser, material_type: str | None = "fabric", product_id: UUID | None = None,
    variant_id: str | None = None, warehouse_id: UUID | None = None, colour: str | None = None, gsm: Decimal | None = None,
    count: str | None = None, fabric_type: str | None = None, q: str | None = None, in_stock: bool = True,
):
    """Stock by batch and warehouse, oldest first (FIFO order). variant_id
    narrows to one SKU; "none" means the item's stock with no SKU."""
    user.require("inventory.view")
    sql, params = _BATCH_SQL, {"c": str(user.company_id)}
    older = _UNTRACKED_SQL
    if material_type:
        sql += " AND p.product_type = :mt"; older += " AND p.product_type = :mt"; params["mt"] = material_type
    if product_id:
        sql += " AND p.id = :p"; older += " AND t.product_id = :p"; params["p"] = str(product_id)
    if variant_id == "none":
        sql += " AND v.id IS NULL"; older += " AND t.variant_id IS NULL"
    elif variant_id:
        try:
            params["v"] = str(UUID(variant_id))
        except ValueError:
            raise HTTPException(422, "variant_id must be a SKU id or 'none'")
        sql += " AND v.id = :v"; older += " AND t.variant_id = :v"
    if warehouse_id:
        sql += " AND bal.warehouse_id = :w"; older += " AND t.warehouse_id = :w"; params["w"] = str(warehouse_id)
    # User-typed text: % and _ are taken literally.
    if colour:
        sql += r" AND l.colour ILIKE :col ESCAPE '\'"; older += " AND false"; params["col"] = like_contains(colour)
    if gsm is not None:
        sql += " AND l.gsm = :gsm"; older += " AND p.gsm = :gsm"; params["gsm"] = gsm
    if count:
        sql += r" AND (l.yarn_count ILIKE :cnt ESCAPE '\' OR p.name ILIKE :cnt ESCAPE '\')"
        older += r" AND p.name ILIKE :cnt ESCAPE '\'"; params["cnt"] = like_contains(count)
    if fabric_type:
        sql += r" AND (p.fabric_type ILIKE :ft ESCAPE '\' OR l.construction ILIKE :ft ESCAPE '\')"
        older += r" AND p.fabric_type ILIKE :ft ESCAPE '\'"; params["ft"] = like_contains(fabric_type)
    if q:
        sql += (r" AND (p.name ILIKE :q ESCAPE '\' OR p.code ILIKE :q ESCAPE '\' OR l.lot_number ILIKE :q ESCAPE '\'"
                r" OR v.sku ILIKE :q ESCAPE '\' OR l.supplier_batch_no ILIKE :q ESCAPE '\')")
        older += r" AND (p.name ILIKE :q ESCAPE '\' OR p.code ILIKE :q ESCAPE '\' OR v.sku ILIKE :q ESCAPE '\')"
        params["q"] = like_contains(q)
    if in_stock:
        sql += " AND bal.on_hand > 0"
    sql = f"SELECT * FROM (({sql}) UNION ALL ({older}{_UNTRACKED_GROUP})) x ORDER BY product_name, sku NULLS FIRST, received_date, lot_number"
    rows = (await db.execute(text(sql), params)).mappings().all()
    return ApiResponse(success=True, data=_hide_costs([dict(r) for r in rows], user))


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
    return ApiResponse(success=True, data=_hide_costs([dict(r) for r in rows], user))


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
    return ApiResponse(success=True, data=_hide_costs([{
        "inventory_lot_id": lid, "lot_number": info.get(lid, {}).get("lot_number") if lid else None,
        "label": info.get(lid, {}).get("lot_number") if lid else "Older stock (before batches)",
        **{k: v for k, v in info.get(lid, {}).items() if k != "id"},
        "unit_cost": cost, "available": qty,
    } for lid, cost, qty in layers], user))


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
            SELECT pe.id, pe.entry_number, pe.entry_date, po.id AS po_id, po.po_number, ven.name AS supplier_name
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
    # Each movement's document, with its page in the app.
    ledger_rows = [SimpleNamespace(**dict(r), reference_link=None) for r in ledger]
    for r in ledger_rows:
        r.reference_number = r.reference_number or None
    await attach_references(db, ledger_rows)
    ledger_out = [vars(r) for r in ledger_rows]
    yarn_batches = source.get("yarn_batches")
    batch = {"id": lot.id, "lot_number": lot.lot_number, "unit_cost": lot.unit_cost, "material_type": lot.material_type,
             "source_type": lot.source_type, "quality_status": lot.quality_status, "rejected_qty": lot.rejected_qty}
    if not user.has_permission("inventory.value"):
        batch["unit_cost"] = None
        if yarn_batches:
            source["yarn_batches"] = _hide_costs(yarn_batches, user)
    return ApiResponse(success=True, data={
        "batch": batch,
        "stock": _hide_costs([dict(r) for r in rows], user), "ledger": _hide_costs(ledger_out, user), "source": source,
        "used_in_lots": _hide_costs([dict(r) for r in used_in], user), "made_into": [dict(r) for r in made_into],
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
    """One yarn / fabric report as JSON, Excel (format=xlsx) or PDF (format=pdf).
    Without inventory.value the money columns and totals are left out, on
    screen and in the files alike."""
    user.require("inventory.view")
    from fastapi.responses import Response
    from app.models.company import Company
    from app.services.fabric_reports import REPORTS, FabricReports, hide_money
    from app.services.retail_reports import to_pdf, to_xlsx
    from app.utils.dates import business_today
    if format not in ("json", "xlsx", "pdf"):
        raise HTTPException(422, "format must be json, xlsx or pdf")
    today = business_today()
    end = to_date or today
    start = from_date or (end - timedelta(days=29))
    try:
        report = await FabricReports(db).run(key, user.company_id, start, end)
    except BusinessRulesError as e:
        _fail(e)
    if not user.has_permission("inventory.value"):
        report = hide_money(report)
    as_of = bool(REPORTS[key].get("as_of"))
    subtitle = f"As of {today:%d %b %Y}" if as_of else f"{start:%d %b %Y} – {end:%d %b %Y}"
    stem = report["title"].replace(" ", "_").replace("&", "and")
    filename = f"{stem}_as_of_{today:%Y%m%d}" if as_of else f"{stem}_{start:%Y%m%d}-{end:%Y%m%d}"
    if format == "xlsx":
        return Response(content=to_xlsx(report, subtitle),
                        media_type="application/vnd.openxmlformats-officedocument.spreadsheetml.sheet",
                        headers={"Content-Disposition": f'attachment; filename="{filename}.xlsx"'})
    if format == "pdf":
        company = (await db.execute(select(Company.name).where(Company.id == user.company_id))).scalar_one_or_none()
        return Response(content=to_pdf(report, subtitle, company), media_type="application/pdf",
                        headers={"Content-Disposition": f'attachment; filename="{filename}.pdf"'})
    return ApiResponse(success=True, data={**report, "subtitle": subtitle, "from_date": start, "to_date": end})
