"""ProductionService: lots, stages, MIS, stage entries, FG output."""
from datetime import date, datetime, timedelta, timezone
from decimal import Decimal
from uuid import UUID, uuid4

from sqlalchemy import Numeric, cast, delete, func, select, text, update
from sqlalchemy.ext.asyncio import AsyncSession
from sqlalchemy.orm import selectinload

from app.domain.business_rules import BusinessRulesError, business_rules
from app.models.company import Company
from app.models.inventory import InventoryLot, InventoryTransaction
from app.models.master import Colour, Product, ProductVariant, Size, Unit
from app.models.production import (
    FabricProcessingEntry, InternalWorker, LotAdditionalCost, LotFabric, LotMaterial, LotPackingMaterial, LotPartColour, LotPartSize,
    LotTrim, LotYarn, MaterialIssue, MaterialIssueItem, ProductionMistakeLog,
    LotDispatch, LotDispatchLine, ProcessMaster, ProductionAuditLog, ProductionLot, ProductionLotSize, ProductionOutput,
    ProductionStage, ProductionStageChallan, ProductionStageEntry, ProductionStageSize, ProductionStageSubProcess, SizeChart, SizeChartItem, Style, StyleAdditionalCost,
    StyleColour, StyleFabric, StyleFabricSize, StylePackingMaterial, StylePackingMaterialSize, StylePart, StylePartColour, StylePartSize, StyleProcess,
    StyleSize, StyleSubProcess, StyleTrim, StyleTrimSize, StyleYarn,
)
from app.models.sales import Customer, SalesOrder, SalesOrderItem
from app.schemas.inventory import IssueParams, ReceiveParams
from app.schemas.production import (
    FabricProcessingComplete, FabricProcessingCreate, FabricProcessingUpdate,
    InternalWorkerCreate,
    LotAdditionalCostCreate, LotAdditionalCostUpdate, LotCostComponentOut, LotCostDetailOut, LotCostSummaryOut,
    LotDispatchCreate, LotSkuProgressOut,
    LotFabricActualUpdate, LotYarnActualUpdate,
    LotMaterialCreate, LotMaterialUpdate,
    LotPackingActualUpdate, LotTrimActualUpdate,
    MaterialIssueCreate, MISItemCreate, MISItemReturnUpdate, MistakeLogCreate,
    ProductionLotCreate, ProductionLotUpdate, StageSubProcessCreate, StageSubProcessUpdate,
    ProductionOutputBatchCreate, ProductionOutputCreate, ProductionOutputLine, SizeChartCreate, StyleSizeIn,
    StageChallanBillUpdate, StageChallanCreate, StageChallanReceive,
    StageCreate, StageEntryCreate, StageSizeUpdate, StageUpdate, StyleCreate, StyleProcessIn,
    TargetPriceCheckOut, TargetPriceSuggestion, normalize_cost_basis,
)
from app.services.inventory import InventoryService
from app.services.sku import build_variant_sku, refresh_product_skus
from app.services.numbering import hold_numbering


# Everything the API's _stage_out() reads off a ProductionStage. Any query
# whose result is serialized through _stage_out must load all of these, or
# Pydantic's sync validation hits an unloaded async relationship and raises
# MissingGreenlet.
_STAGE_OUT_LOADS = (
    selectinload(ProductionStage.entries),
    selectinload(ProductionStage.challans),
    selectinload(ProductionStage.sizes),
    selectinload(ProductionStage.style_process).selectinload(StyleProcess.sub_processes),
    selectinload(ProductionStage.sub_processes),
)


# Everything the API's _lot_out() (and compute_lot_cost_summary, build_lot_bom,
# fabric_blockers) reads off a ProductionLot. get_lot, list_lots and
# create_lot's final re-fetch all use this one set; when they each kept their
# own copy, list_lots and create_lot drifted behind get_lot and both crashed
# with MissingGreenlet as soon as _stage_out started reading stage.sizes and
# stage.style_process.sub_processes.
_LOT_FULL_LOADS = (
    selectinload(ProductionLot.style).selectinload(Style.fabrics),
    selectinload(ProductionLot.style).selectinload(Style.trims),
    selectinload(ProductionLot.style).selectinload(Style.yarns),
    selectinload(ProductionLot.sizes),
    selectinload(ProductionLot.part_colours).selectinload(LotPartColour.style_part),
    selectinload(ProductionLot.part_colours).selectinload(LotPartColour.colour),
    selectinload(ProductionLot.part_colours).selectinload(LotPartColour.sizes),
    selectinload(ProductionLot.stages).selectinload(ProductionStage.entries),
    selectinload(ProductionLot.stages).selectinload(ProductionStage.challans),
    selectinload(ProductionLot.stages).selectinload(ProductionStage.style_process).selectinload(StyleProcess.sub_processes),
    selectinload(ProductionLot.stages).selectinload(ProductionStage.sizes),
    selectinload(ProductionLot.stages).selectinload(ProductionStage.sub_processes),
    selectinload(ProductionLot.additional_costs),
    selectinload(ProductionLot.trims),
    selectinload(ProductionLot.packing_materials).selectinload(LotPackingMaterial.product),
    selectinload(ProductionLot.packing_materials).selectinload(LotPackingMaterial.size),
    selectinload(ProductionLot.lot_fabrics).selectinload(LotFabric.style_part),
    selectinload(ProductionLot.lot_fabrics).selectinload(LotFabric.colour),
    selectinload(ProductionLot.lot_fabrics).selectinload(LotFabric.yarns),
    selectinload(ProductionLot.lot_yarns).selectinload(LotYarn.colour),
    selectinload(ProductionLot.fabric_processing),
    selectinload(ProductionLot.material_issues).selectinload(MaterialIssue.items).selectinload(MaterialIssueItem.product),
    selectinload(ProductionLot.material_issues).selectinload(MaterialIssue.items).selectinload(MaterialIssueItem.variant),
    selectinload(ProductionLot.material_issues).selectinload(MaterialIssue.items).selectinload(MaterialIssueItem.unit),
    selectinload(ProductionLot.outputs),
    selectinload(ProductionLot.dispatches).selectinload(LotDispatch.lines),
)


def _fabric_planned_in_kg(planned_qty: Decimal | None, unit: str | None) -> tuple[Decimal | None, str | None]:
    """A Style can state fabric consumption in grams per piece, but lot
    quantities are compared with stock in kg and yarn requirements are a
    percentage of them, so a lot always carries gram fabric as kg."""
    if (unit or "").strip().lower() not in ("g", "gm", "gram", "grams"):
        return planned_qty, unit
    return (planned_qty / 1000 if planned_qty is not None else None), "kg"


def _stage_accepted_qty(stage: ProductionStage) -> int:
    """The stage's actual accepted output — what flows to the next stage's
    planned_qty. Outsourced stages (vendor/internal_worker) use the job-work
    challan rollup (received_qty); in-house stages use the manual entry
    rollup (output_qty).
    """
    return stage.received_qty if stage.assignment_type else stage.output_qty


def _stage_has_activity(stage: ProductionStage) -> bool:
    return stage.sent_qty > 0 or stage.input_qty > 0


def _stage_actual_cost(stage: ProductionStage) -> Decimal:
    """Actual cost for a stage: rate_per_pc × accepted qty when a rate is
    configured (the agreed per-piece rate is the authoritative billing basis),
    else the sum of the stage's challan bill amounts as a fallback for stages
    billed purely off an invoice with no per-piece rate on file — never both
    summed together, which would double-count the same work.
    """
    if stage.rate_per_pc is not None:
        return (stage.rate_per_pc * _stage_accepted_qty(stage)).quantize(Decimal("0.01"))
    return sum((c.bill_amount or Decimal("0") for c in stage.challans), Decimal("0"))


def _rated_sub_processes(stage: ProductionStage) -> list:
    return [sp for sp in stage.sub_processes if sp.rate_per_pc is not None]


def _out_of_band(rate: Decimal | None, lo: Decimal | None, hi: Decimal | None) -> bool:
    return rate is not None and ((lo is not None and rate < lo) or (hi is not None and rate > hi))


class QuantityValidationError(ValueError):
    """Raised when a production quantity movement would violate OUT ≤ IN
    (Garments_ERP_Style_Master_Specification.md §47.6) — endpoints translate this
    to HTTP 422.
    """


async def _next_seq(db: AsyncSession, prefix: str, company_id: UUID, model_cls) -> str:
    """MIS / OUT numbers: one more than the highest used (or the count, if
    higher), worked out under the numbering lock so two saved at once don't
    collide (D-341)."""
    await hold_numbering(db, company_id, model_cls.__tablename__)
    number_field = next(c for c in model_cls.__table__.columns if c.name in ("issue_number", "output_number"))
    count = (await db.execute(select(func.count()).where(model_cls.company_id == company_id))).scalar() or 0
    highest = (await db.execute(
        select(func.max(cast(func.substring(number_field, f"^{prefix}([0-9]+)$"), Numeric)))
        .where(model_cls.company_id == company_id)
    )).scalar() or 0
    return f"{prefix}{max(count, int(highest)) + 1:05d}"


def _qty_text(q) -> str:
    """12 for whole pieces, 12.5 otherwise."""
    d = Decimal(q).normalize()
    return f"{d:f}" if d != d.to_integral() else str(int(d))


def compute_target_price_check(style: Style) -> TargetPriceCheckOut | None:
    """Deterministic Target Price guidance (§47.18): compare the sum of a Style's
    configured process planned rates against its target price, and — if over
    budget — suggest which stage(s) to reduce, and by how much, to close the gap.

    Pure function of already-loaded data (style.target_price / style.processes) —
    not persisted, so it always reflects the Style's *current* configuration rather
    than a frozen LOT snapshot.
    """
    if style.target_price is None:
        return None
    enabled = [p for p in style.processes if p.is_enabled and p.planned_rate is not None]
    if not enabled:
        return None

    planned_process_cost = sum((p.planned_rate for p in enabled), Decimal("0"))
    target_price = style.target_price
    gap = planned_process_cost - target_price

    suggestions: list[TargetPriceSuggestion] = []
    if gap > 0:
        remaining = gap
        for p in sorted(enabled, key=lambda p: p.planned_rate, reverse=True):
            if remaining <= 0:
                break
            reduction = min(p.planned_rate, remaining)
            suggestions.append(TargetPriceSuggestion(
                process_name=p.process_name, current_rate=p.planned_rate,
                suggested_rate=(p.planned_rate - reduction).quantize(Decimal("0.01")),
                delta=(-reduction).quantize(Decimal("0.01")),
            ))
            remaining -= reduction
        message = (
            f"Over target by ₹{gap.quantize(Decimal('0.01'))} — reduce the rates below to meet ₹{target_price}."
        )
    else:
        message = (
            f"₹{(-gap).quantize(Decimal('0.01'))} of cushion below your target price — "
            "no rate changes needed; this is how much you could raise rates and still meet it."
        )

    return TargetPriceCheckOut(
        planned_process_cost=planned_process_cost.quantize(Decimal("0.01")),
        target_price=target_price, gap=gap.quantize(Decimal("0.01")),
        message=message, suggestions=suggestions,
    )


# Default general wastage tolerance (§47.16) — used only when the Style has no
# single unambiguous fabric-row excess_pct to use instead.
DEFAULT_WASTAGE_PCT = Decimal("3")

_CENTS = Decimal("0.01")


def _cost_component(
    name: str, planned: Decimal | None, actual: Decimal | None, note: str | None = None,
) -> LotCostComponentOut:
    variance_amount = None
    variance_pct = None
    if planned is not None and actual is not None:
        variance_amount = (actual - planned).quantize(_CENTS)
        if planned != 0:
            variance_pct = (variance_amount / planned * 100).quantize(_CENTS)
    return LotCostComponentOut(
        name=name, planned_amount=planned, actual_amount=actual,
        variance_amount=variance_amount, variance_pct=variance_pct, note=note,
    )


# Material issued to a lot, split by what it is; anything else issued shows as
# "Other Materials". Fabric and Trims always show; the rest only when used.
_MATERIAL_GROUPS = (
    ("Fabric Cost", ("fabric",)),
    ("Yarn Cost", ("yarn",)),
    ("Trims Cost", ("trim",)),
    ("Packing Material Cost", ("packing",)),
)


def _material_components(lot: ProductionLot) -> list[LotCostComponentOut]:
    """Fabric, Trims, Packing (and Other) cost rows from the lot's material
    issues, each listing the materials behind it. Needs the issue items'
    product, variant and unit loaded (see _LOT_FULL_LOADS)."""
    groups: dict[str, dict[tuple, dict]] = {}
    for mis in lot.material_issues:
        for item in mis.items:
            ptype = item.product.product_type if item.product else None
            group = next((g for g, types in _MATERIAL_GROUPS if ptype in types), "Other Materials")
            key = (item.product_id, item.variant_id, item.unit_id)
            row = groups.setdefault(group, {}).setdefault(key, {
                "name": item.product.name if item.product else "Material",
                "sku": item.variant.sku if item.variant else None,
                "unit": item.unit.abbreviation if item.unit else None,
                "quantity": Decimal("0"), "amount": Decimal("0"),
            })
            row["quantity"] += item.issued_qty or Decimal("0")
            row["amount"] += item.total_cost or Decimal("0")

    out = []
    for name in [g for g, _ in _MATERIAL_GROUPS] + ["Other Materials"]:
        rows = groups.get(name)
        if not rows and name not in ("Fabric Cost", "Trims Cost"):
            continue
        details = sorted((
            LotCostDetailOut(
                name=r["name"], sku=r["sku"], unit=r["unit"], quantity=r["quantity"],
                amount=r["amount"].quantize(_CENTS),
                unit_cost=(r["amount"] / r["quantity"]).quantize(Decimal("0.0001")) if r["quantity"] else None,
            ) for r in (rows or {}).values()
        ), key=lambda d: -d.amount)
        total = sum((d.amount for d in details), Decimal("0"))
        component = _cost_component(name, None, total, "Issued to the lot, at batch cost (oldest batch first)." if details else "Nothing issued yet.")
        component.details = details
        out.append(component)
    return out


def compute_lot_cost_summary(
    lot: ProductionLot, selling_prices: dict[UUID, tuple[Decimal, str]] | None = None,
    default_wastage_pct: Decimal | None = None,
) -> LotCostSummaryOut:
    """Deterministic LOT cost + profitability aggregation: Material, Wastage,
    Fabric Processing, one row per actual production stage (dynamic — never
    hard-coded to a fixed stage list), Additional Costs, and Agent Commission
    — each independently sourced from data already captured, never fabricated.
    Also derives actual cost/selling-price/profit/margin per saleable piece.

    `selling_prices` is a pre-resolved {product_id: (price, source_label)} map
    (see ProductionService.resolve_selling_prices) — this function stays a
    pure computation with no DB access of its own.

    Requires `lot.stages` (with `.challans`), `lot.fabric_processing`,
    `lot.additional_costs`, `lot.material_issues` (with `.items`), and
    `lot.outputs` eager-loaded.
    """
    warnings: list[str] = []
    selling_prices = selling_prices or {}

    material_cost = sum(
        (item.total_cost for mis in lot.material_issues for item in mis.items),
        Decimal("0"),
    )
    material_components = _material_components(lot)

    # The company's Fabric Variance % (Company Settings), else the 3% fallback.
    base_wastage = default_wastage_pct if default_wastage_pct is not None else DEFAULT_WASTAGE_PCT
    wastage_pct = base_wastage
    fabrics = lot.style.fabrics if lot.style else []
    fabrics_with_excess = [f for f in fabrics if f.excess_pct is not None]
    if len(fabrics) == 1 and fabrics_with_excess:
        wastage_pct = fabrics_with_excess[0].excess_pct
    wastage_amount = (material_cost * wastage_pct / 100).quantize(_CENTS)

    fabric_processing_cost = Decimal("0")
    for f in lot.fabric_processing:
        if f.status == "completed" and f.bill_amount is None:
            warnings.append(f"Fabric processing ({f.process_type}, {f.in_date}) has no bill amount set.")
        fabric_processing_cost += f.bill_amount or Decimal("0")

    # One component row per actual production stage, in lot order — dynamic,
    # not bucketed into a fixed cutting/making/other grouping, so any
    # configured process (Checking, Ironing, Trimming, Fusing, Printing,
    # Embroidery, Washing, ...) shows up under its own real name.
    process_components: list[LotCostComponentOut] = []
    process_actual_total = Decimal("0")
    planned_process_total = Decimal("0")
    for s in lot.stages:
        if _stage_has_activity(s) and s.rate_per_pc is None and not any(c.bill_amount for c in s.challans):
            warnings.append(f"Stage '{s.stage_name}' has activity but no rate or bill set.")
        for c in s.challans:
            if c.status in ("received", "partial") and c.bill_amount is None:
                warnings.append(f"Challan {c.challan_number} ({s.stage_name}) has no bill amount set.")
        actual = _stage_actual_cost(s)
        planned = (s.planned_rate * lot.planned_qty).quantize(_CENTS) if s.planned_rate is not None else None
        process_actual_total += actual
        planned_process_total += planned or Decimal("0")
        accepted = _stage_accepted_qty(s)
        note = None
        if accepted > 0:
            via = {"vendor": " via vendor", "internal_worker": " via internal worker"}.get(s.assignment_type or "", "")
            note = f"{accepted} pcs accepted{via}"
        process_components.append(_cost_component(s.stage_name, planned, actual, note))

    additional_cost = sum(
        (a.actual_amount or Decimal("0") for a in lot.additional_costs if a.cost_type == "additional"),
        Decimal("0"),
    )
    agent_commission = sum(
        (a.actual_amount or Decimal("0") for a in lot.additional_costs if a.cost_type == "agent_commission"),
        Decimal("0"),
    )
    planned_additional_total = sum(
        (a.planned_amount or Decimal("0") for a in lot.additional_costs if a.cost_type == "additional"),
        Decimal("0"),
    )
    planned_agent_commission_total = sum(
        (a.planned_amount or Decimal("0") for a in lot.additional_costs if a.cost_type == "agent_commission"),
        Decimal("0"),
    )

    components = [
        *material_components,
        _cost_component(
            "Wastage / Tolerance", None, wastage_amount,
            f"{wastage_pct}% applied" + ("" if fabrics_with_excess and len(fabrics) == 1 else f" (company default — {base_wastage}% fabric variance)"),
        ),
        _cost_component("Fabric Processing", None, fabric_processing_cost),
        *process_components,
        _cost_component("Additional Costs", planned_additional_total, additional_cost),
        _cost_component("Agent Commission", planned_agent_commission_total or None, agent_commission),
    ]

    total_actual = (
        material_cost + wastage_amount + fabric_processing_cost
        + process_actual_total + additional_cost + agent_commission
    ).quantize(_CENTS)
    total_planned = (planned_process_total + planned_additional_total + planned_agent_commission_total).quantize(_CENTS)

    # Rejected pieces are lost at two different checkpoints — in-process,
    # stage by stage (e.g. Stitching/Checking/Ironing rejecting some of what
    # they receive), and at final goods receipt (ProductionOutput.rejected_qty,
    # first-quality vs rejected at FG receive). Both must count: a lot can
    # lose all 10 of its rejects mid-process and pass every FG receipt
    # cleanly, in which case the FG-only figure would show 0 rejected even
    # though 10 pieces never became saleable.
    first_quality_qty = sum((o.quantity for o in lot.outputs), Decimal("0"))
    fg_rejected_qty = sum((o.rejected_qty or Decimal("0") for o in lot.outputs), Decimal("0"))
    stage_rejected_qty = Decimal(sum((s.rejected_qty for s in lot.stages), 0))
    rejected_qty = fg_rejected_qty + stage_rejected_qty
    total_output_qty = first_quality_qty + rejected_qty
    yield_pct = (first_quality_qty / total_output_qty * 100).quantize(_CENTS) if total_output_qty > 0 else None
    cost_per_piece = (total_actual / first_quality_qty).quantize(_CENTS) if first_quality_qty > 0 else None

    target_price = lot.target_sp
    target_revenue = (target_price * lot.planned_qty).quantize(_CENTS) if target_price is not None else None
    expected_margin_pct = None
    if target_revenue is not None and target_revenue > 0:
        expected_margin_pct = ((target_revenue - total_planned) / target_revenue * 100).quantize(_CENTS)

    # Actual selling price / revenue / profit / margin. Highest priority: the
    # lot's own actual_selling_price, set manually once real sale terms are
    # known (a single number covering all output — the user is stating "this
    # is what we actually sold it for", not asking us to resolve it product
    # by product). Otherwise, resolved per distinct product actually produced
    # (a lot can output more than one FG product) via `selling_prices`
    # (sales-order item, else product MRP), weighted by saleable quantity.
    actual_selling_price_per_piece = None
    selling_price_source = None
    actual_revenue = None
    profit_per_piece = None
    actual_profit = None
    gross_margin_pct = None

    # Pieces sent early carry the price they were sold at; the rest of the
    # lot is priced as below.
    sent_by_product: dict[UUID, Decimal] = {}
    dispatched_qty = Decimal("0")
    dispatched_revenue = Decimal("0")
    for d in lot.dispatches:
        for ln in d.lines:
            dispatched_qty += ln.quantity
            dispatched_revenue += ln.quantity * ln.selling_price
            sent_by_product[ln.product_id] = sent_by_product.get(ln.product_id, Decimal("0")) + ln.quantity
    dispatched_revenue = dispatched_revenue.quantize(_CENTS)
    early = "Early sends" if dispatched_qty > 0 else None

    if first_quality_qty > 0 and lot.actual_selling_price is not None:
        rest = max(first_quality_qty - dispatched_qty, Decimal("0"))
        actual_revenue = (dispatched_revenue + lot.actual_selling_price * rest).quantize(_CENTS)
        sold = dispatched_qty + rest
        actual_selling_price_per_piece = (actual_revenue / sold).quantize(_CENTS) if sold > 0 else None
        selling_price_source = "Early sends + set on lot" if early and rest > 0 else (early or "Set on lot")
    elif first_quality_qty > 0:
        qty_by_product: dict[UUID, Decimal] = {}
        for o in lot.outputs:
            qty_by_product[o.product_id] = qty_by_product.get(o.product_id, Decimal("0")) + o.quantity
        revenue_total = dispatched_revenue
        resolved_qty = dispatched_qty
        sources: set[str] = set()
        unresolved = 0
        for pid, qty in qty_by_product.items():
            qty = max(qty - sent_by_product.get(pid, Decimal("0")), Decimal("0"))
            if qty <= 0:
                continue
            price_info = selling_prices.get(pid)
            if price_info is None:
                unresolved += 1
                continue
            price, source = price_info
            revenue_total += qty * price
            resolved_qty += qty
            sources.add(source)
        if unresolved:
            warnings.append(
                f"Selling price not configured for {unresolved} product(s) produced on this lot — "
                "actual revenue/profit/margin exclude them."
            )
        if resolved_qty > 0:
            actual_revenue = revenue_total.quantize(_CENTS)
            actual_selling_price_per_piece = (actual_revenue / resolved_qty).quantize(_CENTS)
            rest_source = sources.pop() if len(sources) == 1 else (f"{len(sources)} sources" if sources else None)
            selling_price_source = f"{early} + {rest_source}" if early and rest_source else (early or rest_source)

    if actual_selling_price_per_piece is not None and cost_per_piece is not None:
        profit_per_piece = (actual_selling_price_per_piece - cost_per_piece).quantize(_CENTS)
        if actual_revenue is not None:
            actual_profit = (actual_revenue - total_actual).quantize(_CENTS)
        if actual_selling_price_per_piece > 0:
            gross_margin_pct = (
                (actual_selling_price_per_piece - cost_per_piece) / actual_selling_price_per_piece * 100
            ).quantize(_CENTS)

    is_final = lot.status in ("completed", "packing")

    return LotCostSummaryOut(
        components=components,
        total_planned=total_planned,
        total_actual=total_actual,
        first_quality_qty=first_quality_qty,
        rejected_qty=rejected_qty,
        total_output_qty=total_output_qty,
        yield_pct=yield_pct,
        cost_per_first_quality_piece=cost_per_piece,
        dispatched_qty=dispatched_qty,
        dispatched_revenue=dispatched_revenue,
        target_price=target_price,
        target_revenue=target_revenue,
        expected_margin_pct=expected_margin_pct,
        actual_selling_price_per_piece=actual_selling_price_per_piece,
        selling_price_source=selling_price_source,
        actual_revenue=actual_revenue,
        profit_per_piece=profit_per_piece,
        actual_profit=actual_profit,
        gross_margin_pct=gross_margin_pct,
        is_final=is_final,
        missing_rate_warnings=warnings,
    )


# Style sections that lots point back to: (style model, lot column holding
# the link, how a replaced row is matched to its new version on style edit).
# Yarns come before fabrics because deleting a style fabric also deletes its
# yarns, so their lot links must already have moved.
_STYLE_LOT_LINKS = (
    (StyleYarn, LotYarn.style_yarn_id, lambda r: (r.yarn_name, r.colour_id)),
    (StyleFabric, LotFabric.style_fabric_id, lambda r: (r.fabric_name, r.style_part_id, r.colour_id)),
    (StyleTrim, LotTrim.style_trim_id, lambda r: (r.trim_name, r.style_part_id, r.colour_id)),
    (StyleProcess, ProductionStage.style_process_id, lambda r: (r.process_name, r.style_part_id)),
    (StylePackingMaterial, LotPackingMaterial.style_packing_material_id, lambda r: (r.material_name,)),
    (StyleAdditionalCost, LotAdditionalCost.style_additional_cost_id, lambda r: (r.cost_type, r.description)),
    (StylePartColour, LotPartColour.style_part_colour_id, lambda r: (r.style_part_id, r.colour_id)),
)



def planned_cost(basis: str | None, rate: Decimal | None, pieces: int | None, selling_price: Decimal | None) -> Decimal | None:
    """A lot's planned amount for an additional cost: a lump sum as entered,
    ₹ per piece x pieces, or % of selling value (selling price x pieces).
    None when it can't be worked out yet (e.g. no target price for a %)."""
    if rate is None:
        return None
    basis = normalize_cost_basis(basis)
    if basis == "lumpsum":
        return Decimal(rate).quantize(Decimal("0.01"))
    if not pieces:
        return None
    if basis == "per_piece":
        return (Decimal(rate) * pieces).quantize(Decimal("0.01"))
    if selling_price is None:
        return None
    return (Decimal(rate) / 100 * Decimal(selling_price) * pieces).quantize(Decimal("0.01"))

class ProductionService:
    def __init__(self, db: AsyncSession):
        self.db = db
        self.inv = InventoryService(db)

    async def resolve_selling_prices(self, lot: ProductionLot) -> dict[UUID, tuple[Decimal, str]]:
        """Actual selling price per FG product this lot produced, highest
        priority first: (1) the real order price, when this lot is linked to
        a sales order and that order prices the product; (2) the product's
        configured MRP. Products the lot didn't actually output aren't
        resolved. Pure DB reads — used to feed compute_lot_cost_summary(),
        which stays a pure computation with no I/O of its own.
        """
        product_ids = {o.product_id for o in lot.outputs}
        if not product_ids:
            return {}

        resolved: dict[UUID, tuple[Decimal, str]] = {}

        if lot.sales_order_id:
            result = await self.db.execute(
                select(SalesOrderItem, SalesOrder.order_number)
                .join(SalesOrder, SalesOrder.id == SalesOrderItem.sales_order_id)
                .where(SalesOrderItem.sales_order_id == lot.sales_order_id, SalesOrderItem.product_id.in_(product_ids))
            )
            for item, order_number in result.all():
                resolved[item.product_id] = (item.unit_price, f"Sales Order {order_number}")

        remaining = product_ids - resolved.keys()
        if remaining:
            result = await self.db.execute(
                select(Product).where(Product.id.in_(remaining), Product.mrp.is_not(None))
            )
            for product in result.scalars().all():
                resolved[product.id] = (product.mrp, "Product MRP")

        return resolved

    async def _next_lot_number(self, company_id: UUID) -> str:
        """Concurrency-safe lot number from document_sequences (SELECT FOR UPDATE)."""
        result = await self.db.execute(
            text("""
                SELECT prefix, separator, year_format, next_number, padding
                FROM document_sequences
                WHERE company_id = :cid AND document_type = 'production_lot'
                FOR UPDATE
            """),
            {"cid": str(company_id)},
        )
        row = result.mappings().first()
        if row is None:
            # Fallback if sequence row is missing
            count = (await self.db.execute(
                select(func.count()).where(ProductionLot.company_id == company_id)
            )).scalar() or 0
            return f"LOT{count + 1:05d}"

        prefix = row["prefix"] or "LOT"
        sep = row["separator"] or ""
        next_num = row["next_number"]
        padding = row["padding"] or 5
        year_format = row["year_format"] or ""

        year_part = ""
        if year_format:
            _fmt = {"YY": "%y", "YYYY": "%Y"}.get(year_format, year_format)
            year_part = datetime.now(timezone.utc).strftime(_fmt) + sep

        lot_number = f"{prefix}{sep}{year_part}{str(next_num).zfill(padding)}"

        await self.db.execute(
            text("""
                UPDATE document_sequences SET next_number = next_number + 1
                WHERE company_id = :cid AND document_type = 'production_lot'
            """),
            {"cid": str(company_id)},
        )
        return lot_number

    async def _next_challan_number(self, company_id: UUID) -> str:
        """Concurrency-safe job-work challan number from document_sequences —
        mirrors _next_lot_number()'s SELECT FOR UPDATE / increment shape.
        """
        result = await self.db.execute(
            text("""
                SELECT prefix, separator, year_format, next_number, padding
                FROM document_sequences
                WHERE company_id = :cid AND document_type = 'job_work_challan'
                FOR UPDATE
            """),
            {"cid": str(company_id)},
        )
        row = result.mappings().first()
        if row is None:
            count = (await self.db.execute(
                select(func.count()).select_from(ProductionStageChallan)
                .join(ProductionStage, ProductionStage.id == ProductionStageChallan.production_stage_id)
                .join(ProductionLot, ProductionLot.id == ProductionStage.production_lot_id)
                .where(ProductionLot.company_id == company_id)
            )).scalar() or 0
            return f"JWC{count + 1:05d}"

        prefix = row["prefix"] or "JWC"
        sep = row["separator"] or ""
        next_num = row["next_number"]
        padding = row["padding"] or 4
        year_format = row["year_format"] or ""

        year_part = ""
        if year_format:
            _fmt = {"YY": "%y", "YYYY": "%Y"}.get(year_format, year_format)
            year_part = datetime.now(timezone.utc).strftime(_fmt) + sep

        challan_number = f"{prefix}{sep}{year_part}{str(next_num).zfill(padding)}"

        await self.db.execute(
            text("""
                UPDATE document_sequences SET next_number = next_number + 1
                WHERE company_id = :cid AND document_type = 'job_work_challan'
            """),
            {"cid": str(company_id)},
        )
        return challan_number

    # ── Styles ─────────────────────────────────────────────────────────────

    async def list_styles(self, company_id: UUID) -> list[Style]:
        result = await self.db.execute(
            select(Style).where(Style.company_id == company_id)
            .order_by(Style.created_at.desc().nulls_last(), Style.name)   # newest first
        )
        return result.scalars().all()

    def _style_detail_query(self):
        return select(Style).options(
            selectinload(Style.product).selectinload(Product.hsn),
            selectinload(Style.brand),
            selectinload(Style.sizes),
            selectinload(Style.colours),
            selectinload(Style.part_colours).selectinload(StylePartColour.style_part),
            selectinload(Style.part_colours).selectinload(StylePartColour.sizes),
            selectinload(Style.yarns).selectinload(StyleYarn.style_fabric),
            selectinload(Style.yarns).selectinload(StyleYarn.colour),
            selectinload(Style.fabrics).selectinload(StyleFabric.size_breakdown),
            selectinload(Style.fabrics).selectinload(StyleFabric.style_part),
            selectinload(Style.processes).selectinload(StyleProcess.sub_processes),
            selectinload(Style.processes).selectinload(StyleProcess.style_part),
            selectinload(Style.trims).selectinload(StyleTrim.size_breakdown),
            selectinload(Style.trims).selectinload(StyleTrim.style_part),
            selectinload(Style.trims).selectinload(StyleTrim.colour),
            selectinload(Style.packing_materials),
            selectinload(Style.additional_costs),
        )

    async def get_style(self, style_id: UUID, company_id: UUID) -> Style | None:
        result = await self.db.execute(
            self._style_detail_query().where(Style.id == style_id, Style.company_id == company_id)
        )
        return result.scalar_one_or_none()

    async def _check_style_unique(self, body: StyleCreate, company_id: UUID, style_id: UUID | None = None) -> None:
        """Two styles can't share a name (their SKUs start with it) or a code
        (it becomes the SKU of the style's product)."""
        def same(col, value):
            q = select(Style.name).where(Style.company_id == company_id, func.lower(func.trim(col)) == value.strip().lower())
            return q.where(Style.id != style_id) if style_id else q
        if (await self.db.execute(same(Style.name, body.name).limit(1))).first():
            raise BusinessRulesError("DUPLICATE_STYLE", f"A style called “{body.name}” already exists. Give this one another name.")
        if body.code:
            other = (await self.db.execute(same(Style.code, body.code).limit(1))).scalar_one_or_none()
            if other is not None:
                raise BusinessRulesError("DUPLICATE_STYLE_CODE", f"The code {body.code} is already used by the style “{other}”.")

    async def _product_style_name(self, product_id: UUID, company_id: UUID, style_id: UUID | None) -> str | None:
        """The name of another style already making this product, if any."""
        q = select(Style.name).where(Style.company_id == company_id, Style.product_id == product_id)
        if style_id:
            q = q.where(Style.id != style_id)
        return (await self.db.execute(q.limit(1))).scalar_one_or_none()

    async def _resolve_style_product(
        self, body: StyleCreate, company_id: UUID, user_id: UUID, existing_product_id: UUID | None = None,
        style_id: UUID | None = None,
    ) -> UUID:
        """Every Style must have a real sellable Product/SKU master behind it
        (Garments_ERP_Style_Master_Specification.md §4-5) rather than Style
        duplicating product identity in free-text fields. If the caller
        points at an existing Product, (re)link it (company-scoped, error
        otherwise); if the Style is already linked and the caller didn't ask
        to change it, keep that link; otherwise auto-create one from the
        Style's own fields so the guarantee holds without an extra manual step.
        """
        if body.product_id:
            result = await self.db.execute(
                select(Product).where(Product.id == body.product_id, Product.company_id == company_id)
            )
            product = result.scalar_one_or_none()
            if not product:
                raise BusinessRulesError("product_not_found", "Linked product not found")
            # Only a finished good can be what a style makes; linking a fabric
            # or trim would put the style's SKUs and output stock under it.
            if product.product_type != "finished_good" and product.id != existing_product_id:
                raise BusinessRulesError(
                    "product_not_finished_good",
                    f"{product.name} is not a finished good. A style can only be linked to a finished-goods product.",
                )
            # One product per style: a second style on it would mix both
            # styles' SKUs and stock.
            if product.id != existing_product_id:
                taken_by = await self._product_style_name(product.id, company_id, style_id)
                if taken_by:
                    raise BusinessRulesError(
                        "product_in_use", f"{product.name} is already the product of the style “{taken_by}”. Pick another product, or leave it blank to make a new one.",
                    )
            return product.id

        if existing_product_id:
            return existing_product_id

        # A finished-goods product already carrying the style's code is this
        # style's product: link it rather than trip the unique product code.
        code = body.code or f"STY-{uuid4().hex[:8].upper()}"
        same_code = (await self.db.execute(
            select(Product).where(Product.company_id == company_id, Product.code == code)
        )).scalar_one_or_none()
        if same_code is not None:
            if (same_code.product_type == "finished_good" and same_code.deleted_at is None
                    and not await self._product_style_name(same_code.id, company_id, style_id)):
                return same_code.id
            code = f"{code}-{uuid4().hex[:4].upper()}"

        product = Product(
            company_id=company_id,
            code=code,
            name=body.name, product_type="finished_good",
            gender=body.gender, season=body.season, brand_id=body.brand_id,
            created_by=user_id,
        )
        self.db.add(product)
        await self.db.flush()
        return product.id

    async def _settle_size_skus(self, style: Style, removed: set, added: set) -> str | None:
        """When sizes leave a style, their SKUs go off only when it is safe:
        no stock in any warehouse and not on an open order form with pieces
        still to pack. The rest stay on, and the message says why. A size put
        back on the style brings its SKUs back on. (O-1, decided 2026-12-22.)"""
        if not style.product_id or not (removed or added):
            return None
        from app.models.sales import SalesOrder, SalesOrderItem
        if added:
            await self.db.execute(
                update(ProductVariant)
                .where(ProductVariant.product_id == style.product_id, ProductVariant.size_id.in_(added),
                       ProductVariant.is_active.is_(False))
                .values(is_active=True))
        if not removed:
            return None
        variants = (await self.db.execute(
            select(ProductVariant).where(ProductVariant.product_id == style.product_id,
                                         ProductVariant.size_id.in_(removed), ProductVariant.is_active.is_(True))
            .order_by(ProductVariant.sku)
        )).scalars().all()
        if not variants:
            return None
        ids = [v.id for v in variants]
        stock = dict((await self.db.execute(
            select(InventoryTransaction.variant_id, func.sum(InventoryTransaction.quantity * InventoryTransaction.direction))
            .where(InventoryTransaction.company_id == style.company_id, InventoryTransaction.variant_id.in_(ids))
            .group_by(InventoryTransaction.variant_id)
        )).all())
        on_order: dict = {}
        for vid, number in (await self.db.execute(
            select(SalesOrderItem.variant_id, SalesOrder.order_number)
            .join(SalesOrder, SalesOrder.id == SalesOrderItem.sales_order_id)
            .where(SalesOrder.company_id == style.company_id, SalesOrderItem.variant_id.in_(ids),
                   SalesOrder.status.in_(("confirmed", "processing", "partial")),
                   SalesOrder.closed_short_at.is_(None),
                   SalesOrderItem.quantity > func.coalesce(SalesOrderItem.delivered_qty, 0))
            .order_by(SalesOrder.order_number)
        )).all():
            on_order.setdefault(vid, []).append(number)
        off, kept = [], []
        for v in variants:
            why = []
            qty = Decimal(stock.get(v.id) or 0)
            if qty != 0:
                why.append(f"{_qty_text(qty)} in stock")
            if v.id in on_order:
                nums = sorted(set(on_order[v.id]))
                why.append("on open order " + ", ".join(nums[:3]) + (f" and {len(nums) - 3} more" if len(nums) > 3 else ""))
            if why:
                kept.append(f"{v.sku} ({'; '.join(why)})")
            else:
                v.is_active = False
                off.append(v.sku)
        await self.db.flush()
        parts = []
        if off:
            parts.append(f"Switched off {len(off)} SKU{'s' if len(off) != 1 else ''} of the removed size{'s' if len(removed) != 1 else ''}: {', '.join(off)}.")
        if kept:
            parts.append(f"Kept on, switch off on the product when clear: {', '.join(kept)}.")
        return " ".join(parts) or None

    async def _ensure_variants(self, style: Style) -> None:
        """Turns a Style's size x colour combinations into real ProductVariant
        SKUs under its linked product (§4: "Style + applicable variant
        dimensions = SKU/variant"). Existence-checked so repeated calls (every
        update_style run) never duplicate a variant that already exists.
        """
        if not style.product_id:
            return
        # Query fresh rather than via style.sizes/style.colours: update_style
        # deletes+reinserts those child rows earlier in the same session, and
        # the already-identity-mapped `style` object's relationship
        # collections won't reflect that without an explicit reload.
        size_ids = (await self.db.execute(
            select(StyleSize.size_id).where(StyleSize.style_id == style.id)
        )).scalars().all()
        colour_ids = (await self.db.execute(
            select(StyleColour.colour_id).where(StyleColour.style_id == style.id)
        )).scalars().all()
        sizes = size_ids or [None]
        # Styles packed in boxes are stocked by size alone (IC-332-45);
        # packed separately, each size and colour is its own SKU (IC-298-XL-White).
        colours = [None] if style.final_output_unit == "Boxes" else (colour_ids or [None])
        if sizes == [None] and colours == [None]:
            return

        existing = await self.db.execute(
            select(ProductVariant.size_id, ProductVariant.colour_id)
            .where(ProductVariant.product_id == style.product_id, ProductVariant.style_part_id.is_(None),
                   ProductVariant.dia.is_(None))
        )
        existing_pairs = {(row.size_id, row.colour_id) for row in existing}

        product = (await self.db.execute(select(Product).where(Product.id == style.product_id))).scalar_one()
        for size_id in sizes:
            for colour_id in colours:
                if (size_id, colour_id) in existing_pairs:
                    continue
                sku = await build_variant_sku(self.db, product.name, size_id, colour_id)
                self.db.add(ProductVariant(product_id=style.product_id, sku=sku, size_id=size_id, colour_id=colour_id))
                existing_pairs.add((size_id, colour_id))
        await self.db.flush()

    async def _ensure_part_variants(self, style: Style) -> None:
        """Mirrors _ensure_variants, but for Style Parts (Production Module
        Reorganisation Phase 1): one variant per (part, colour, size) a part
        is configured for, in ADDITION to the style's regular whole-garment
        variants — these track the individual part (e.g. "Collar-M-Red"),
        not the assembled product. A style with no parts configured
        generates none of these, so it's a pure no-op for every style that
        existed before this feature.
        """
        if not style.product_id:
            return
        part_colours = (await self.db.execute(
            select(StylePartColour).where(StylePartColour.style_id == style.id)
            .options(selectinload(StylePartColour.sizes))
        )).scalars().all()
        if not part_colours:
            return

        existing = await self.db.execute(
            select(ProductVariant.style_part_id, ProductVariant.size_id, ProductVariant.colour_id)
            .where(ProductVariant.product_id == style.product_id, ProductVariant.style_part_id.isnot(None))
        )
        existing_triples = {(row.style_part_id, row.size_id, row.colour_id) for row in existing}

        product = (await self.db.execute(select(Product).where(Product.id == style.product_id))).scalar_one()
        for pc in part_colours:
            size_ids = [s.size_id for s in pc.sizes] or [None]
            for size_id in size_ids:
                key = (pc.style_part_id, size_id, pc.colour_id)
                if key in existing_triples:
                    continue
                sku = await build_variant_sku(self.db, product.name, size_id, pc.colour_id, pc.style_part_id)
                self.db.add(ProductVariant(
                    product_id=style.product_id, sku=sku, size_id=size_id,
                    colour_id=pc.colour_id, style_part_id=pc.style_part_id,
                ))
                existing_triples.add(key)
        await self.db.flush()

    async def _fetch_process_masters(self, processes: list, company_id: UUID) -> dict[UUID, "ProcessMaster"]:
        ids = {p.process_master_id for p in processes if p.process_master_id}
        if not ids:
            return {}
        result = await self.db.execute(
            select(ProcessMaster).where(ProcessMaster.id.in_(ids), ProcessMaster.company_id == company_id)
        )
        return {pm.id: pm for pm in result.scalars().all()}

    def _build_style_process(self, style_id: UUID, proc: StyleProcessIn, masters: dict, now: datetime) -> StyleProcess:
        """Builds a StyleProcess row, filling tolerance/unit/rate fields from
        the linked ProcessMaster's defaults only where the style-specific
        value is None — the style-specific value always wins (§26).
        """
        master = masters.get(proc.process_master_id) if proc.process_master_id else None
        return StyleProcess(
            style_id=style_id, seq=proc.seq, process_name=proc.process_name,
            process_master_id=proc.process_master_id, style_part_id=proc.style_part_id,
            is_enabled=proc.is_enabled,
            tolerance_pct=proc.tolerance_pct if proc.tolerance_pct is not None else (master.default_tolerance_pct if master else None),
            input_unit=proc.input_unit if proc.input_unit is not None else (master.default_unit if master else None),
            output_unit=proc.output_unit if proc.output_unit is not None else (master.default_unit if master else None),
            conversion_rule=proc.conversion_rule,
            min_rate=proc.min_rate if proc.min_rate is not None else (master.default_min_rate if master else None),
            max_rate=proc.max_rate if proc.max_rate is not None else (master.default_max_rate if master else None),
            planned_rate=proc.planned_rate if proc.planned_rate is not None else (master.default_planned_rate if master else None),
            notes=proc.notes, created_at=now,
        )

    async def _fetch_size_chart_items(self, sizes: list, company_id: UUID) -> dict[tuple, Decimal | None]:
        """Returns {(size_chart_id, size_id): quantity} for every chart
        referenced by `sizes`, scoped to this company.
        """
        chart_ids = {s.size_chart_id for s in sizes if s.size_chart_id}
        if not chart_ids:
            return {}
        result = await self.db.execute(
            select(SizeChartItem.size_chart_id, SizeChartItem.size_id, SizeChartItem.quantity)
            .join(SizeChart, SizeChart.id == SizeChartItem.size_chart_id)
            .where(SizeChartItem.size_chart_id.in_(chart_ids), SizeChart.company_id == company_id)
        )
        return {(row.size_chart_id, row.size_id): row.quantity for row in result.all()}

    def _build_style_size(self, style_id: UUID, sz: StyleSizeIn, chart_items: dict, now: datetime) -> StyleSize:
        """Builds a StyleSize row, falling back to the linked SizeChartItem's
        quantity only when the incoming style-specific quantity is None —
        the style-specific value always wins (§26, same rule as processes).
        """
        quantity = sz.quantity
        if quantity is None and sz.size_chart_id:
            quantity = chart_items.get((sz.size_chart_id, sz.size_id))
        return StyleSize(
            style_id=style_id, size_id=sz.size_id, sort_order=sz.sort_order,
            quantity=quantity, size_chart_id=sz.size_chart_id, created_at=now,
        )

    # ── Size Chart Master ────────────────────────────────────────────────

    async def list_size_charts(self, company_id: UUID) -> list[SizeChart]:
        result = await self.db.execute(
            select(SizeChart).where(SizeChart.company_id == company_id)
            .options(selectinload(SizeChart.items)).order_by(SizeChart.name)
        )
        return result.scalars().all()

    async def get_size_chart(self, chart_id: UUID, company_id: UUID) -> SizeChart | None:
        result = await self.db.execute(
            select(SizeChart).where(SizeChart.id == chart_id, SizeChart.company_id == company_id)
            .options(selectinload(SizeChart.items))
        )
        return result.scalar_one_or_none()

    async def _check_size_chart_name(self, name: str, company_id: UUID, chart_id: UUID | None = None) -> None:
        q = select(SizeChart.id).where(SizeChart.company_id == company_id, func.lower(SizeChart.name) == name.lower())
        if chart_id:
            q = q.where(SizeChart.id != chart_id)
        if (await self.db.execute(q.limit(1))).first():
            raise BusinessRulesError("DUPLICATE_SIZE_CHART", f"A size chart called “{name}” already exists.")

    async def create_size_chart(self, body: SizeChartCreate, company_id: UUID) -> SizeChart:
        await self._check_size_chart_name(body.name, company_id)
        now = datetime.now(timezone.utc)
        chart = SizeChart(company_id=company_id, name=body.name, created_at=now)
        self.db.add(chart)
        await self.db.flush()
        for it in body.items:
            self.db.add(SizeChartItem(size_chart_id=chart.id, size_id=it.size_id, quantity=it.quantity, sort_order=it.sort_order))
        await self.db.flush()
        return await self.get_size_chart(chart.id, company_id)

    async def update_size_chart(self, chart_id: UUID, body: SizeChartCreate, company_id: UUID) -> SizeChart | None:
        chart = await self.get_size_chart(chart_id, company_id)
        if not chart:
            return None
        await self._check_size_chart_name(body.name, company_id, chart_id)
        chart.name = body.name
        await self.db.execute(delete(SizeChartItem).where(SizeChartItem.size_chart_id == chart_id))
        await self.db.flush()
        for it in body.items:
            self.db.add(SizeChartItem(size_chart_id=chart_id, size_id=it.size_id, quantity=it.quantity, sort_order=it.sort_order))
        await self.db.flush()
        # `chart` was loaded above before the delete+reinsert — its `items`
        # collection is stale in the session identity map (the exact bug
        # fixed for update_style in Phase 2). Expire before the re-fetch.
        self.db.expire(chart)
        return await self.get_size_chart(chart_id, company_id)

    async def delete_size_chart(self, chart_id: UUID, company_id: UUID) -> bool:
        chart = await self.get_size_chart(chart_id, company_id)
        if not chart:
            return False
        await self.db.delete(chart)
        await self.db.flush()
        return True

    async def create_style(self, body: StyleCreate, company_id: UUID, user_id: UUID) -> Style:
        """Create a Style Master: the complete production blueprint.

        Every section (sizes, colours, yarn, fabric, process workflow with
        sub-processes/tolerance/units/rates, trims, packing materials) is
        persisted in one transaction — see
        Garments_ERP_Style_Master_Specification.md §21.
        """
        now = datetime.now(timezone.utc)
        await self._check_style_unique(body, company_id)
        product_id = await self._resolve_style_product(body, company_id, user_id)
        s = Style(
            company_id=company_id, created_at=now, created_by=user_id,
            name=body.name, code=body.code, description=body.description,
            garment_type=body.garment_type, gender=body.gender, season=body.season,
            final_output_unit=body.final_output_unit, target_price=body.target_price,
            pieces_per_box=body.pieces_per_box, fabric_source=body.fabric_source,
            product_id=product_id, brand_id=body.brand_id,
        )
        self.db.add(s)
        await self.db.flush()

        size_chart_items = await self._fetch_size_chart_items(body.sizes, company_id)
        for sz in body.sizes:
            self.db.add(self._build_style_size(s.id, sz, size_chart_items, now))

        for cl in body.colours:
            self.db.add(StyleColour(style_id=s.id, colour_id=cl.colour_id, sort_order=cl.sort_order, created_at=now))

        for pc in body.part_colours:
            spc = StylePartColour(
                style_id=s.id, style_part_id=pc.style_part_id, colour_id=pc.colour_id,
                sort_order=pc.sort_order, created_at=now,
            )
            self.db.add(spc)
            await self.db.flush()
            for psz in pc.sizes:
                self.db.add(StylePartSize(style_part_colour_id=spc.id, size_id=psz.size_id, quantity=psz.quantity, sort_order=psz.sort_order))

        fabric_ids: list[UUID] = []
        for fb in body.fabrics:
            sf = StyleFabric(
                style_id=s.id, fabric_name=fb.fabric_name, product_id=fb.product_id, lot_id=fb.lot_id,
                style_part_id=fb.style_part_id, colour_id=fb.colour_id, source_type=fb.source_type,
                knit_dia=fb.knit_dia, finish_dia=fb.finish_dia,
                consumption=fb.consumption, unit=fb.unit, excess_pct=fb.excess_pct,
                gsm=fb.gsm, dyeing_rate=fb.dyeing_rate, printing_rate=fb.printing_rate,
                notes=fb.notes, created_at=now,
            )
            self.db.add(sf)
            await self.db.flush()
            fabric_ids.append(sf.id)
            for fsz in fb.size_breakdown:
                self.db.add(StyleFabricSize(style_fabric_id=sf.id, size_id=fsz.size_id, quantity=fsz.quantity))

        for yn in body.yarns:
            self.db.add(StyleYarn(
                style_id=s.id, yarn_name=yn.yarn_name, lot_id=yn.lot_id,
                style_fabric_id=fabric_ids[yn.fabric_index] if yn.fabric_index is not None else None,
                colour_id=yn.colour_id, counts=yn.counts, consumption_pct=yn.consumption_pct,
                quantity=yn.quantity, unit=yn.unit, notes=yn.notes, created_at=now,
            ))

        process_masters = await self._fetch_process_masters(body.processes, company_id)
        for proc in body.processes:
            p = self._build_style_process(s.id, proc, process_masters, now)
            self.db.add(p)
            await self.db.flush()
            for sub in proc.sub_processes:
                self.db.add(StyleSubProcess(
                    style_process_id=p.id, seq=sub.seq, name=sub.name,
                    min_rate=sub.min_rate, max_rate=sub.max_rate, planned_rate=sub.planned_rate,
                    notes=sub.notes, created_at=now,
                ))

        for tr in body.trims:
            t = StyleTrim(
                style_id=s.id, trim_name=tr.trim_name, lot_id=tr.lot_id,
                style_part_id=tr.style_part_id, colour_id=tr.colour_id,
                quantity=tr.quantity, unit=tr.unit, category=tr.category, trim_type=tr.trim_type,
                process_seq=tr.process_seq,
                excess_pct=tr.excess_pct, notes=tr.notes, created_at=now,
            )
            self.db.add(t)
            await self.db.flush()
            for tsz in tr.size_breakdown:
                self.db.add(StyleTrimSize(style_trim_id=t.id, size_id=tsz.size_id, quantity=tsz.quantity))

        for pm in body.packing_materials:
            spm = StylePackingMaterial(
                style_id=s.id, material_name=pm.material_name, product_id=pm.product_id, quantity=pm.quantity,
                unit=pm.unit, excess_pct=pm.excess_pct, category=pm.category,
                consumption_stage=pm.consumption_stage, notes=pm.notes, created_at=now,
            )
            if pm.category == "Sizable":
                spm.size_materials = [StylePackingMaterialSize(size_id=x.size_id, material_name=x.material_name.strip(),
                                                               product_id=x.product_id) for x in pm.size_materials]
            self.db.add(spm)

        for ac in body.additional_costs:
            self.db.add(StyleAdditionalCost(
                style_id=s.id, cost_type=ac.cost_type, description=ac.description,
                amount=ac.amount, basis=normalize_cost_basis(ac.basis), tds_pct=ac.tds_pct,
                party_vendor_id=ac.party_vendor_id, notes=ac.notes, created_at=now,
            ))

        await self.db.flush()
        style = await self.get_style(s.id, company_id)
        await self._ensure_variants(style)
        await self._ensure_part_variants(style)
        return style

    async def clone_style(self, style_id: UUID, company_id: UUID, user_id: UUID) -> Style | None:
        """Clone an existing Style into a new, independently-editable Style.

        Per Garments_ERP_Style_Master_Specification.md §47.22: fetch the source,
        build a fresh create-payload from it, and reuse create_style() so the
        clone goes through the exact same validated insert path as a normal new
        Style rather than a bespoke deep-copy.
        """
        source = await self.get_style(style_id, company_id)
        if not source:
            return None

        _fabric_index_by_id = {fb.id: i for i, fb in enumerate(source.fabrics)}
        # A copy needs a name of its own: "X (Copy)", then "X (Copy 2)", ...
        taken = {n.strip().lower() for n in (await self.db.execute(
            select(Style.name).where(Style.company_id == company_id)
        )).scalars().all()}
        copy_name, n = f"{source.name} (Copy)", 1
        while copy_name.lower() in taken:
            n += 1
            copy_name = f"{source.name} (Copy {n})"
        payload = StyleCreate(
            name=copy_name, code=None, description=source.description,
            garment_type=source.garment_type, gender=source.gender, season=source.season,
            final_output_unit=source.final_output_unit, target_price=source.target_price,
            pieces_per_box=source.pieces_per_box, fabric_source=source.fabric_source,
            sizes=[{"size_id": x.size_id, "sort_order": x.sort_order, "quantity": x.quantity, "size_chart_id": x.size_chart_id} for x in source.sizes],
            colours=[{"colour_id": x.colour_id, "sort_order": x.sort_order} for x in source.colours],
            part_colours=[{
                "style_part_id": x.style_part_id, "colour_id": x.colour_id, "sort_order": x.sort_order,
                "sizes": [{"size_id": sz.size_id, "quantity": sz.quantity, "sort_order": sz.sort_order} for sz in x.sizes],
            } for x in source.part_colours],
            yarns=[{
                "yarn_name": x.yarn_name, "lot_id": x.lot_id,
                "fabric_index": _fabric_index_by_id.get(x.style_fabric_id),
                "colour_id": x.colour_id, "counts": x.counts, "consumption_pct": x.consumption_pct,
                "quantity": x.quantity, "unit": x.unit, "notes": x.notes,
            } for x in source.yarns],
            fabrics=[{"fabric_name": x.fabric_name, "product_id": x.product_id, "lot_id": x.lot_id, "consumption": x.consumption,
                       "style_part_id": x.style_part_id, "colour_id": x.colour_id, "source_type": x.source_type,
                       "knit_dia": x.knit_dia, "finish_dia": x.finish_dia,
                       "unit": x.unit, "excess_pct": x.excess_pct, "gsm": x.gsm,
                       "dyeing_rate": x.dyeing_rate, "printing_rate": x.printing_rate, "notes": x.notes,
                       "size_breakdown": [{"size_id": sb.size_id, "quantity": sb.quantity} for sb in x.size_breakdown]}
                      for x in source.fabrics],
            processes=[{
                "seq": p.seq, "process_name": p.process_name, "process_master_id": p.process_master_id,
                "style_part_id": p.style_part_id, "is_enabled": p.is_enabled,
                "tolerance_pct": p.tolerance_pct, "input_unit": p.input_unit, "output_unit": p.output_unit,
                "conversion_rule": p.conversion_rule, "min_rate": p.min_rate, "max_rate": p.max_rate,
                "planned_rate": p.planned_rate, "notes": p.notes,
                "sub_processes": [{"seq": sp.seq, "name": sp.name, "min_rate": sp.min_rate, "max_rate": sp.max_rate, "planned_rate": sp.planned_rate, "notes": sp.notes} for sp in p.sub_processes],
            } for p in source.processes],
            trims=[{"trim_name": x.trim_name, "lot_id": x.lot_id, "style_part_id": x.style_part_id, "colour_id": x.colour_id,
                     "quantity": x.quantity, "unit": x.unit,
                     "category": x.category, "trim_type": x.trim_type, "process_seq": x.process_seq, "excess_pct": x.excess_pct, "notes": x.notes,
                     "size_breakdown": [{"size_id": sb.size_id, "quantity": sb.quantity} for sb in x.size_breakdown]}
                    for x in source.trims],
            packing_materials=[{"material_name": x.material_name, "product_id": x.product_id, "quantity": x.quantity, "unit": x.unit,
                                  "excess_pct": x.excess_pct, "consumption_stage": x.consumption_stage,
                                  "category": x.category,
                                  "size_materials": [{"size_id": m.size_id, "material_name": m.material_name, "product_id": m.product_id}
                                                     for m in x.size_materials],
                                  "notes": x.notes} for x in source.packing_materials],
            additional_costs=[{"cost_type": x.cost_type, "description": x.description, "amount": x.amount,
                                 "basis": x.basis, "tds_pct": x.tds_pct, "party_vendor_id": x.party_vendor_id, "notes": x.notes}
                                for x in source.additional_costs],
        )
        return await self.create_style(payload, company_id, user_id)

    async def update_style(self, style_id: UUID, body: StyleCreate, company_id: UUID, user_id: UUID) -> Style | None:
        """Update a Style Master: full replace of scalar fields and every child section.

        This never touches existing LOTs — a LOT's production_stages were
        snapshotted from the Style at creation time and are independent rows
        from that moment on (see Garments_ERP_Style_Master_Specification.md §2).
        """
        s = await self.get_style(style_id, company_id)
        if not s:
            return None

        await self._check_style_unique(body, company_id, style_id)
        now = datetime.now(timezone.utc)
        old_name = s.name
        s.name = body.name
        s.code = body.code
        s.description = body.description
        s.garment_type = body.garment_type
        s.gender = body.gender
        s.season = body.season
        s.final_output_unit = body.final_output_unit
        s.pieces_per_box = body.pieces_per_box
        s.fabric_source = body.fabric_source
        s.target_price = body.target_price
        s.product_id = await self._resolve_style_product(body, company_id, user_id, existing_product_id=s.product_id, style_id=style_id)
        s.brand_id = body.brand_id
        s.updated_at = now
        # A product made for this style follows the style's name, and so do
        # its SKUs (they start with the product name).
        if s.product_id and body.name != old_name:
            product = (await self.db.execute(select(Product).where(Product.id == s.product_id))).scalar_one()
            if product.product_type == "finished_good" and product.name == old_name:
                product.name = body.name
                await self.db.flush()
                await refresh_product_skus(self.db, product)

        # Sizes and colours have nothing pointing at them, so they are simply
        # replaced. Every other section is referenced by the lots made from
        # this style, so its old rows stay until the new ones exist and each
        # lot's link has been moved across (see _relink_lots_and_drop_old).
        old_size_ids = set((await self.db.execute(
            select(StyleSize.size_id).where(StyleSize.style_id == style_id))).scalars().all())
        new_size_ids = {sz.size_id for sz in body.sizes}
        await self.db.execute(delete(StyleSize).where(StyleSize.style_id == style_id))
        await self.db.execute(delete(StyleColour).where(StyleColour.style_id == style_id))
        old_keys = {}
        for model, _, key in _STYLE_LOT_LINKS:
            rows = (await self.db.execute(select(model).where(model.style_id == style_id))).scalars().all()
            old_keys[model] = [(row.id, key(row)) for row in rows]
        await self.db.flush()

        size_chart_items = await self._fetch_size_chart_items(body.sizes, company_id)
        for sz in body.sizes:
            self.db.add(self._build_style_size(style_id, sz, size_chart_items, now))

        for cl in body.colours:
            self.db.add(StyleColour(style_id=style_id, colour_id=cl.colour_id, sort_order=cl.sort_order, created_at=now))

        for pc in body.part_colours:
            spc = StylePartColour(
                style_id=style_id, style_part_id=pc.style_part_id, colour_id=pc.colour_id,
                sort_order=pc.sort_order, created_at=now,
            )
            self.db.add(spc)
            await self.db.flush()
            for psz in pc.sizes:
                self.db.add(StylePartSize(style_part_colour_id=spc.id, size_id=psz.size_id, quantity=psz.quantity, sort_order=psz.sort_order))

        fabric_ids: list[UUID] = []
        for fb in body.fabrics:
            sf = StyleFabric(
                style_id=style_id, fabric_name=fb.fabric_name, product_id=fb.product_id, lot_id=fb.lot_id,
                style_part_id=fb.style_part_id, colour_id=fb.colour_id, source_type=fb.source_type,
                knit_dia=fb.knit_dia, finish_dia=fb.finish_dia,
                consumption=fb.consumption, unit=fb.unit, excess_pct=fb.excess_pct,
                gsm=fb.gsm, dyeing_rate=fb.dyeing_rate, printing_rate=fb.printing_rate,
                notes=fb.notes, created_at=now,
            )
            self.db.add(sf)
            await self.db.flush()
            fabric_ids.append(sf.id)
            for fsz in fb.size_breakdown:
                self.db.add(StyleFabricSize(style_fabric_id=sf.id, size_id=fsz.size_id, quantity=fsz.quantity))

        for yn in body.yarns:
            self.db.add(StyleYarn(
                style_id=style_id, yarn_name=yn.yarn_name, lot_id=yn.lot_id,
                style_fabric_id=fabric_ids[yn.fabric_index] if yn.fabric_index is not None else None,
                colour_id=yn.colour_id, counts=yn.counts, consumption_pct=yn.consumption_pct,
                quantity=yn.quantity, unit=yn.unit, notes=yn.notes, created_at=now,
            ))

        process_masters = await self._fetch_process_masters(body.processes, company_id)
        for proc in body.processes:
            p = self._build_style_process(style_id, proc, process_masters, now)
            self.db.add(p)
            await self.db.flush()
            for sub in proc.sub_processes:
                self.db.add(StyleSubProcess(
                    style_process_id=p.id, seq=sub.seq, name=sub.name,
                    min_rate=sub.min_rate, max_rate=sub.max_rate, planned_rate=sub.planned_rate,
                    notes=sub.notes, created_at=now,
                ))

        for tr in body.trims:
            t = StyleTrim(
                style_id=style_id, trim_name=tr.trim_name, lot_id=tr.lot_id,
                style_part_id=tr.style_part_id, colour_id=tr.colour_id,
                quantity=tr.quantity, unit=tr.unit, category=tr.category, trim_type=tr.trim_type,
                process_seq=tr.process_seq,
                excess_pct=tr.excess_pct, notes=tr.notes, created_at=now,
            )
            self.db.add(t)
            await self.db.flush()
            for tsz in tr.size_breakdown:
                self.db.add(StyleTrimSize(style_trim_id=t.id, size_id=tsz.size_id, quantity=tsz.quantity))

        for pm in body.packing_materials:
            spm = StylePackingMaterial(
                style_id=style_id, material_name=pm.material_name, product_id=pm.product_id, quantity=pm.quantity,
                unit=pm.unit, excess_pct=pm.excess_pct, category=pm.category,
                consumption_stage=pm.consumption_stage, notes=pm.notes, created_at=now,
            )
            if pm.category == "Sizable":
                spm.size_materials = [StylePackingMaterialSize(size_id=x.size_id, material_name=x.material_name.strip(),
                                                               product_id=x.product_id) for x in pm.size_materials]
            self.db.add(spm)

        for ac in body.additional_costs:
            self.db.add(StyleAdditionalCost(
                style_id=style_id, cost_type=ac.cost_type, description=ac.description,
                amount=ac.amount, basis=normalize_cost_basis(ac.basis), tds_pct=ac.tds_pct,
                party_vendor_id=ac.party_vendor_id, notes=ac.notes, created_at=now,
            ))

        await self.db.flush()
        await self._relink_lots_and_drop_old(style_id, old_keys)
        # `s` (now `style`) was loaded at the top of this method, before the
        # delete+reinsert of every child section above - its relationship
        # collections (sizes, colours, processes, ...) are stale in the
        # session identity map. Expire so the re-fetch below actually reloads
        # them instead of silently returning the pre-update snapshot.
        self.db.expire(s)
        style = await self.get_style(style_id, company_id)
        await self._ensure_variants(style)
        await self._ensure_part_variants(style)
        # What happened to the SKUs of sizes taken off (or put back); the
        # endpoint adds it to its message.
        self.size_sku_note = await self._settle_size_skus(
            style, old_size_ids - new_size_ids, new_size_ids - old_size_ids)
        return style

    async def _relink_lots_and_drop_old(self, style_id: UUID, old_keys: dict) -> None:
        """Moves every lot link from a replaced style row to the new row that
        matches it (same name, part and colour), clears links whose row is
        gone, then deletes the old rows. Lots copied what they need when
        they were created, so a cleared link only loses the style-side
        lookup, never lot data.
        """
        for model, lot_column, key in _STYLE_LOT_LINKS:
            old = old_keys[model]
            if not old:
                continue
            old_ids = [row_id for row_id, _ in old]
            new_rows = (await self.db.execute(
                select(model).where(model.style_id == style_id, model.id.notin_(old_ids))
            )).scalars().all()
            new_by_key: dict = {}
            for row in new_rows:
                new_by_key.setdefault(key(row), []).append(row.id)
            for old_id, old_key in old:
                matches = new_by_key.get(old_key)
                new_id = matches.pop(0) if matches else None
                await self.db.execute(
                    update(lot_column.class_).where(lot_column == old_id).values({lot_column.key: new_id})
                )
            await self.db.execute(delete(model).where(model.id.in_(old_ids)))
        await self.db.flush()

    # ── Production Lots ────────────────────────────────────────────────────

    async def list_lots(
        self, company_id: UUID, status: str | None = None,
        page: int = 1, page_size: int = 50,
    ) -> tuple[list[ProductionLot], int]:
        q = (
            select(ProductionLot)
            .where(ProductionLot.company_id == company_id)
            .options(*_LOT_FULL_LOADS)
        )
        if status:
            q = q.where(ProductionLot.status == status)
        total = (await self.db.execute(select(func.count()).select_from(q.subquery()))).scalar() or 0
        q = q.order_by(ProductionLot.created_at.desc()).offset((page - 1) * page_size).limit(page_size)
        return (await self.db.execute(q)).scalars().all(), total

    async def get_lot(self, lot_id: UUID, company_id: UUID) -> ProductionLot | None:
        result = await self.db.execute(
            select(ProductionLot)
            .where(ProductionLot.id == lot_id, ProductionLot.company_id == company_id)
            .options(*_LOT_FULL_LOADS)
        )
        return result.scalar_one_or_none()

    async def build_lot_bom(self, lot: ProductionLot) -> dict:
        """Consolidated BOM (Phase 6) — one view across Yarn/Fabric/Trims/
        Packing Materials, each line showing required vs. available stock.
        "Available" is only computed where a line is linked to a specific
        received batch (lot_id on the originating Style* row); otherwise
        left unknown (None) rather than guessed.

        Reconciliation (spec rule 15 — don't double-count): a fabric
        sourced "from yarn" is marked informational — its yarn components
        are what's actually procured, not the fabric itself — mirroring
        the reference tool's own "produced from yarn, no separate
        planning needed" convention.
        """
        style_fabric_lot_id = {f.id: f.lot_id for f in (lot.style.fabrics if lot.style else [])}
        style_trim_lot_id = {t.id: t.lot_id for t in (lot.style.trims if lot.style else [])}
        # Lines not tied to one batch are matched to their product (the
        # material list's product, else the same name in the product master)
        # and show that product's stock in every warehouse.
        product_by_name: dict[tuple[str, str], UUID] = {}
        for pid, name, kind in (await self.db.execute(
            select(Product.id, Product.name, Product.product_type).where(
                Product.company_id == lot.company_id, Product.product_type.in_(("fabric", "trim")),
                Product.deleted_at.is_(None))
        )).all():
            product_by_name.setdefault((kind, name.strip().lower()), pid)
        material_products = {
            (kind, name.strip().lower()): pid for pid, name, kind in (await self.db.execute(
                select(Product.id, Product.name, Product.product_type).join(LotMaterial, LotMaterial.product_id == Product.id)
                .where(LotMaterial.production_lot_id == lot.id)
            )).all()
        }

        async def _line(name, unit, required, lot_ref_id, extra):
            available = None
            if lot_ref_id:
                available = await self.inv.get_lot_balance(lot_ref_id)
            else:
                key = (extra.get("category") == "trim" and "trim" or "fabric", (name or "").strip().lower())
                product_id = material_products.get(key) or product_by_name.get(key)
                if product_id:
                    available = await self.inv.get_total_balance(lot.company_id, product_id)
            shortage = None
            if available is not None and required is not None:
                shortage = max(required - max(available, Decimal("0")), Decimal("0"))   # stock below zero counts as none
            return {
                "name": name, "unit": unit, "required_qty": required,
                "available_qty": available, "shortage_qty": shortage, **extra,
            }

        fabric_lines = []
        for fb in lot.lot_fabrics:
            fabric_lines.append(await _line(
                fb.fabric_name, fb.unit, fb.planned_qty,
                style_fabric_lot_id.get(fb.style_fabric_id),
                {
                    "id": fb.id, "category": "fabric",
                    "style_part_name": fb.style_part.name if fb.style_part else None,
                    "colour_name": fb.colour.name if fb.colour else None,
                    "is_informational": False, "notes": None,
                },
            ))
        # Garment lots don't plan yarn (it's consumed in Yarn to Fabric Production).
        yarn_lines: list = []

        trim_lines = []
        for tr in lot.trims:
            trim_lines.append(await _line(
                tr.trim_name, tr.unit, tr.planned_qty,
                style_trim_lot_id.get(tr.style_trim_id),
                {"id": tr.id, "category": "trim", "style_part_name": None, "colour_name": None, "is_informational": False, "notes": None},
            ))

        packing_lines = []
        for pm in lot.packing_materials:
            available = None
            if pm.product_id:
                available = await self.inv.get_total_balance(lot.company_id, pm.product_id)
            shortage = max(pm.planned_qty - available, Decimal("0")) if (available is not None and pm.planned_qty is not None) else None
            packing_lines.append({
                "id": pm.id, "category": "packing", "name": pm.material_name, "unit": pm.unit,
                "required_qty": pm.planned_qty, "available_qty": available, "shortage_qty": shortage,
                "style_part_name": None, "colour_name": None, "is_informational": False, "notes": None,
            })

        all_lines = fabric_lines + yarn_lines + trim_lines + packing_lines
        return {
            "production_lot_id": lot.id, "lot_number": lot.lot_number,
            "fabric": fabric_lines, "yarn": yarn_lines, "trims": trim_lines, "packing_materials": packing_lines,
            "total_lines": len(all_lines),
            "shortage_lines": sum(1 for l in all_lines if l["shortage_qty"] not in (None, Decimal("0"))),
        }

    async def update_stage_size(
        self, stage_id: UUID, size_id: UUID, body: StageSizeUpdate, company_id: UUID,
    ) -> ProductionStageSize | None:
        """Record size-wise Accepted/Rejected/Rework for one stage (Phase 9
        — Checking: "receive only quantities released from Cutting", don't
        send rejected items to Packing unless the workflow permits it).
        accepted + rejected + rework can never exceed what came in for that
        size — same validation discipline as the existing aggregate check.
        """
        result = await self.db.execute(
            select(ProductionStageSize)
            .join(ProductionStage, ProductionStage.id == ProductionStageSize.production_stage_id)
            .where(
                ProductionStageSize.production_stage_id == stage_id,
                ProductionStageSize.size_id == size_id,
                ProductionStage.production_lot_id.in_(
                    select(ProductionLot.id).where(ProductionLot.company_id == company_id)
                ),
            )
        )
        row = result.scalar_one_or_none()
        if not row:
            return None
        accepted = body.accepted_qty if body.accepted_qty is not None else row.accepted_qty
        rejected = body.rejected_qty if body.rejected_qty is not None else row.rejected_qty
        rework = body.rework_qty if body.rework_qty is not None else row.rework_qty
        if accepted + rejected + rework > row.input_qty:
            raise QuantityValidationError(
                f"Accepted + Rejected + Rework ({accepted + rejected + rework}) cannot exceed "
                f"the incoming quantity for this size ({row.input_qty})."
            )
        row.accepted_qty = accepted
        row.rejected_qty = rejected
        row.rework_qty = rework
        if body.defect_reason is not None:
            row.defect_reason = body.defect_reason or None
        row.updated_at = datetime.now(timezone.utc)
        await self.db.flush()

        # Mirror _propagate_to_next_stage, but at size granularity: the next
        # stage's per-size input_qty was only ever seeded on the lot's FIRST
        # stage (create_lot, above) — every later stage starts at 0 with no
        # path to fill it in, which silently blocks size-wise tracking past
        # stage 1. Push this size's newly-accepted qty into the next stage's
        # own ProductionStageSize row (creating it if this is its first size
        # update), the same way the aggregate planned_qty already flows.
        stage = (await self.db.execute(select(ProductionStage).where(ProductionStage.id == stage_id))).scalar_one()
        nxt = await self._next_stage(stage)
        if nxt is not None:
            nxt_row = (await self.db.execute(
                select(ProductionStageSize).where(
                    ProductionStageSize.production_stage_id == nxt.id, ProductionStageSize.size_id == size_id,
                )
            )).scalar_one_or_none()
            if nxt_row is None:
                self.db.add(ProductionStageSize(
                    production_stage_id=nxt.id, size_id=size_id, input_qty=accepted, updated_at=datetime.now(timezone.utc),
                ))
            else:
                nxt_row.input_qty = accepted
                nxt_row.updated_at = datetime.now(timezone.utc)
            await self.db.flush()
        return row

    # Stage-type buckets for the "Completed (Consolidated)" view — Cutting
    # covers all pre-QC making/finishing work, Checking is QC, Packing is
    # packing, matching the same vocabulary the lot's own status uses.
    _SUMMARY_BUCKETS: list[tuple[str, str, set[str]]] = [
        ("cutting", "Cutting", {"cutting", "making", "finishing"}),
        ("checking", "Checking", {"qc"}),
        ("packing", "Packing", {"packing", "dispatch"}),
    ]

    def build_lot_production_summary(self, lot: ProductionLot) -> dict:
        """The "Completed (Consolidated)" view (Phase 9) — every figure
        derived from stage transactions (ProductionStageSize rollups
        across all stages in each bucket), never a separately-maintained
        total, per the spec's own rule.
        """
        buckets = []
        cut_qty = checked_qty = accepted_qty = packed_qty = rejected_qty = rework_qty = 0
        for key, label, stage_types in self._SUMMARY_BUCKETS:
            relevant = [s for s in lot.stages if s.stage_type in stage_types]
            b_input = b_accepted = b_rejected = b_rework = 0
            for st in relevant:
                for sz in st.sizes:
                    b_input += sz.input_qty
                    b_accepted += sz.accepted_qty
                    b_rejected += sz.rejected_qty
                    b_rework += sz.rework_qty
            b_pending = max(b_input - b_accepted - b_rejected - b_rework, 0)
            buckets.append({
                "stage_type": key, "label": label, "input_qty": b_input,
                "accepted_qty": b_accepted, "rejected_qty": b_rejected,
                "rework_qty": b_rework, "pending_qty": b_pending,
            })
            rejected_qty += b_rejected
            rework_qty += b_rework
            if key == "cutting":
                cut_qty = b_accepted
            elif key == "checking":
                checked_qty = b_input
                accepted_qty = b_accepted
            elif key == "packing":
                packed_qty = b_accepted

        return {
            "production_lot_id": lot.id, "lot_number": lot.lot_number, "planned_qty": lot.planned_qty,
            "cut_qty": cut_qty, "checked_qty": checked_qty, "accepted_qty": accepted_qty, "packed_qty": packed_qty,
            "rejected_qty": rejected_qty, "rework_qty": rework_qty,
            "remaining_qty": max(lot.planned_qty - packed_qty, 0),
            "buckets": buckets,
        }

    async def _dispatch_reconciliation(self, lot: ProductionLot) -> tuple[Decimal, Decimal]:
        """Dispatch and DC reconciliation (Phase 11) — how much of what this
        lot produced has actually shipped, and how much of that came back.
        The only linkage between a production lot and its deliveries today
        is indirect (lot -> sales order -> delivery items against that
        order's line items); a lot never linked to a sales order has
        nothing to reconcile against, which is reported as 0/0 rather than
        guessed."""
        early = sum((ln.quantity for d in lot.dispatches for ln in d.lines), Decimal("0"))
        if not lot.sales_order_id:
            return early, Decimal("0")
        result = await self.db.execute(
            text("""
                SELECT
                    COALESCE((SELECT SUM(di.quantity) FROM delivery_items di
                              JOIN deliveries d ON d.id = di.delivery_id
                              WHERE d.sales_order_id = :so), 0) AS dispatched,
                    COALESCE((SELECT SUM(sri.quantity) FROM sales_return_items sri
                              JOIN delivery_items di2 ON di2.id = sri.delivery_item_id
                              JOIN deliveries d2 ON d2.id = di2.delivery_id
                              WHERE d2.sales_order_id = :so), 0) AS returned
            """),
            {"so": str(lot.sales_order_id)},
        )
        row = result.first()
        return early + Decimal(row.dispatched), Decimal(row.returned)

    async def build_production_dashboard(self, company_id: UUID) -> dict:
        """Production Progress Dashboard (Phase 11) — consolidates, across
        every non-cancelled lot: size/colour pending quantities (via the
        Phase 9 production summary), material shortages (via the Phase 6
        BOM), process-wise rejection/rework, production cost variance (via
        the existing cost summary), and dispatch/DC reconciliation. Every
        figure is read from the same, already-correct per-lot computations
        used elsewhere (get_lot/build_lot_bom/build_lot_production_summary/
        compute_lot_cost_summary) rather than a second, parallel
        calculation that could disagree with them.
        """
        lot_ids_result = await self.db.execute(
            select(ProductionLot.id)
            .where(ProductionLot.company_id == company_id, ProductionLot.status != "cancelled")
            .order_by(ProductionLot.created_at.desc())
        )
        lot_ids = [r[0] for r in lot_ids_result.fetchall()]

        rows: list[dict] = []
        totals = {
            "lots": 0, "planned_qty": 0, "produced_qty": 0, "pending_qty": 0,
            "rejected_qty": 0, "rework_qty": 0, "material_shortage_lines": 0,
            "cost_planned": Decimal("0"), "cost_actual": Decimal("0"), "cost_variance_amount": Decimal("0"),
            "dispatched_qty": Decimal("0"), "returned_qty": Decimal("0"),
        }
        lots_by_status: dict[str, int] = {}

        for lid in lot_ids:
            lot = await self.get_lot(lid, company_id)
            if not lot:
                continue
            summary = self.build_lot_production_summary(lot)
            bom = await self.build_lot_bom(lot)
            selling_prices = await self.resolve_selling_prices(lot)
            cost = compute_lot_cost_summary(lot, selling_prices, await self.default_wastage_pct(company_id))
            dispatched_qty, returned_qty = await self._dispatch_reconciliation(lot)

            cost_planned = cost.total_planned or Decimal("0")
            # Variance only once some actual cost is in; before that the whole
            # plan would read as a saving.
            variance_amount = cost_planned - cost.total_actual if cost.total_actual else None

            # Rejected follows the stage entries, challans and FG receipts, as
            # the lot's cost summary and yield do (H9, 2026-12-22); the size
            # grid is an optional view that isn't always filled. Pending is
            # what is neither received good nor rejected yet.
            rejected = int(cost.rejected_qty or 0)
            pending = max(lot.planned_qty - (lot.actual_qty or 0) - rejected, 0)

            rows.append({
                "lot_id": lot.id, "lot_number": lot.lot_number,
                "style_name": lot.style.name if lot.style else None,
                "style_code": lot.style.code if lot.style else None,
                "customer_id": lot.customer_id, "status": lot.status,
                "planned_qty": lot.planned_qty, "produced_qty": lot.actual_qty,
                "pending_qty": pending, "rejected_qty": rejected,
                "rework_qty": summary["rework_qty"], "yield_pct": cost.yield_pct,
                "material_shortage_lines": bom["shortage_lines"],
                "cost_planned": cost_planned, "cost_actual": cost.total_actual,
                "cost_variance_amount": variance_amount,
                "dispatched_qty": dispatched_qty, "returned_qty": returned_qty,
                "undispatched_qty": max(Decimal(lot.actual_qty) - dispatched_qty, Decimal("0")),
            })

            totals["lots"] += 1
            totals["planned_qty"] += lot.planned_qty
            totals["produced_qty"] += lot.actual_qty
            totals["pending_qty"] += pending
            totals["rejected_qty"] += rejected
            totals["rework_qty"] += summary["rework_qty"]
            totals["material_shortage_lines"] += bom["shortage_lines"]
            totals["cost_planned"] += cost_planned
            totals["cost_actual"] += cost.total_actual
            if variance_amount is not None:
                totals["cost_variance_amount"] += variance_amount
            totals["dispatched_qty"] += dispatched_qty
            totals["returned_qty"] += returned_qty
            lots_by_status[lot.status] = lots_by_status.get(lot.status, 0) + 1

        return {"rows": rows, "totals": totals, "lots_by_status": lots_by_status}

    # Style process names don't carry a stage_type (cutting/making/finishing/qc/
    # packing/dispatch) the way ProductionStage requires; this maps the
    # business-workflow vocabulary from the spec onto that fixed enum so any
    # configured process name still lands in a valid stage_type bucket.
    _STAGE_TYPE_KEYWORDS: list[tuple[str, str]] = [
        ("cut", "cutting"), ("qc", "qc"), ("check", "qc"), ("inspect", "qc"),
        ("pack", "packing"), ("dispatch", "dispatch"), ("iron", "finishing"),
        ("finish", "finishing"), ("trim", "finishing"),
    ]

    def _infer_stage_type(self, process_name: str) -> str:
        lowered = process_name.lower()
        for keyword, stage_type in self._STAGE_TYPE_KEYWORDS:
            if keyword in lowered:
                return stage_type
        return "making"

    async def create_lot(self, body: ProductionLotCreate, company_id: UUID, user_id: UUID) -> ProductionLot:
        """Create a LOT — the actual production instance of a Style.

        Per Garments_ERP_Style_Master_Specification.md §2/§22/§25, the LOT
        snapshots the Style Master's configured process workflow (not a
        hard-coded universal sequence) plus its final output unit and
        version at creation time; later edits to the Style must not
        retroactively change this LOT.
        """
        now = datetime.now(timezone.utc)
        lot_number = (body.lot_number or "").strip() or await self._next_lot_number(company_id)
        # Size-wise quantities, when given, are the plan; the total follows
        # them (and drives every per-piece requirement below).
        sizes_total = sum(sz.planned_qty for sz in body.sizes)
        if sizes_total:
            body.planned_qty = sizes_total

        style: Style | None = None
        if body.style_id:
            style_result = await self.db.execute(
                select(Style)
                .where(Style.id == body.style_id, Style.company_id == company_id)
                .options(
                    selectinload(Style.processes).selectinload(StyleProcess.sub_processes),
                    selectinload(Style.additional_costs),
                    selectinload(Style.sizes),
                    selectinload(Style.trims).selectinload(StyleTrim.size_breakdown),
                    selectinload(Style.packing_materials),
                    selectinload(Style.fabrics).selectinload(StyleFabric.size_breakdown),
                    selectinload(Style.yarns),
                    selectinload(Style.part_colours).selectinload(StylePartColour.sizes),
                )
            )
            style = style_result.scalar_one_or_none()
            if style is not None and not style.is_active:
                raise BusinessRulesError("STYLE_INACTIVE", f"The style “{style.name}” is inactive. Reactivate it on its page to make a lot from it.")

        # Target price falls back to the Style's baseline (§47.18) when the
        # caller doesn't explicitly set one on the LOT.
        target_sp = body.target_sp
        if target_sp is None and style is not None:
            target_sp = style.target_price

        lot = ProductionLot(
            company_id=company_id, lot_number=lot_number,
            style_id=body.style_id, customer_id=body.customer_id,
            sales_order_id=body.sales_order_id, order_ref=body.order_ref,
            planned_qty=body.planned_qty, colour_id=body.colour_id,
            planned_weight_kg=body.planned_weight_kg, delivery_date=body.delivery_date,
            season=body.season, target_sp=target_sp, notes=body.notes,
            final_output_unit=style.final_output_unit if style else None,
            pieces_per_box=body.pieces_per_box if body.pieces_per_box is not None else (style.pieces_per_box if style else None),
            style_version=style.version if style else None,
            created_by=user_id, created_at=now, updated_at=now,
        )
        self.db.add(lot)
        await self.db.flush()

        # Snapshot Style Additional Costs / Agent Commission (§47.14/§47.28) —
        # planned_amount is frozen here; actual_amount is recorded during execution.
        if style:
            for ac in style.additional_costs:
                basis = normalize_cost_basis(ac.basis)
                self.db.add(LotAdditionalCost(
                    production_lot_id=lot.id, style_additional_cost_id=ac.id,
                    cost_type=ac.cost_type, description=ac.description,
                    planned_amount=planned_cost(basis, ac.amount, body.planned_qty, target_sp),
                    rate=ac.amount, basis=basis, tds_pct=ac.tds_pct,
                    party_vendor_id=ac.party_vendor_id, notes=ac.notes,
                    created_at=now,
                ))

        for ac in body.additional_costs:
            basis = normalize_cost_basis(ac.basis)
            self.db.add(LotAdditionalCost(
                production_lot_id=lot.id, cost_type=ac.cost_type, description=ac.description,
                planned_amount=planned_cost(basis, ac.rate, body.planned_qty, target_sp) if ac.rate is not None else ac.planned_amount,
                rate=ac.rate, actual_amount=ac.actual_amount, basis=basis, tds_pct=ac.tds_pct,
                party_vendor_id=ac.party_vendor_id, notes=ac.notes, created_at=now,
            ))

        trims_by_process_seq: dict[int | None, list[LotTrim]] = {}
        resolved_size_qty: dict[UUID, int] = {}
        if body.sizes:
            for sz in body.sizes:
                self.db.add(ProductionLotSize(
                    production_lot_id=lot.id, size_id=sz.size_id, planned_qty=sz.planned_qty,
                ))
                resolved_size_qty[sz.size_id] = sz.planned_qty
        elif style:
            # §1.1: "quantity for each size must be configurable and
            # reusable from Style Creation" - default the LOT's per-size
            # plan from the Style's own quantities when the caller didn't
            # explicitly provide sizes.
            for ssz in style.sizes:
                if ssz.quantity is not None:
                    self.db.add(ProductionLotSize(
                        production_lot_id=lot.id, size_id=ssz.size_id, planned_qty=int(ssz.quantity),
                    ))
                    resolved_size_qty[ssz.size_id] = int(ssz.quantity)

        # Part/Colour/Size planned quantities (Phase 8 — the Order->Style->
        # Part->Colour->Size->Planned Quantity hierarchy at the actual lot
        # level): explicit override wins, else pre-filled from the Style's
        # own part_colours/sizes template, same convention as plain sizes.
        if body.part_colours:
            for pc in body.part_colours:
                lpc = LotPartColour(
                    production_lot_id=lot.id, style_part_id=pc.style_part_id, colour_id=pc.colour_id,
                    sort_order=pc.sort_order, created_at=now,
                )
                self.db.add(lpc)
                await self.db.flush()
                for psz in pc.sizes:
                    self.db.add(LotPartSize(
                        lot_part_colour_id=lpc.id, size_id=psz.size_id, sort_order=0,
                        planned_qty=psz.planned_qty or resolved_size_qty.get(psz.size_id, 0), weight_g=psz.weight_g,
                    ))
        elif style:
            for spc in style.part_colours:
                lpc = LotPartColour(
                    production_lot_id=lot.id, style_part_colour_id=spc.id, style_part_id=spc.style_part_id,
                    colour_id=spc.colour_id, sort_order=spc.sort_order, created_at=now,
                )
                self.db.add(lpc)
                await self.db.flush()
                # The style gives grams per piece for this part and size; the
                # lot's own size plan gives how many pieces.
                for ssz in spc.sizes:
                    if ssz.quantity is not None:
                        self.db.add(LotPartSize(
                            lot_part_colour_id=lpc.id, size_id=ssz.size_id, sort_order=ssz.sort_order,
                            planned_qty=resolved_size_qty.get(ssz.size_id, 0), weight_g=ssz.quantity,
                        ))

        if style:
            trims_by_process_seq = await self._copy_style_materials(
                lot.id, style, resolved_size_qty, body.planned_qty, now,
            )

        # Stages are sorted by created_at for display (ProductionStage has no
        # explicit seq column); stagger by a millisecond per row so creation
        # order — which is the intended process order — sorts deterministically
        # instead of tying on an identical `now` timestamp.
        #
        # Only the FIRST stage is stamped with the LOT's planned_qty — nothing
        # has flowed through the later stages yet, so their planned_qty stays
        # None until the preceding stage's actual accepted output propagates
        # into it (see _propagate_to_next_stage). Previously every stage got
        # the LOT's original planned_qty unconditionally, which is the root
        # cause of a downstream stage showing the LOT quantity instead of the
        # previous stage's actual accepted quantity.
        created_stages: list[ProductionStage] = []
        company_wastage = await self.default_wastage_pct(company_id)
        if style and style.processes:
            for i, proc in enumerate(sorted((p for p in style.processes if p.is_enabled), key=lambda p: p.seq)):
                stage_time = now + timedelta(milliseconds=i)
                st = ProductionStage(
                    production_lot_id=lot.id, style_process_id=proc.id,
                    stage_type=self._infer_stage_type(proc.process_name),
                    stage_name=proc.process_name, planned_qty=body.planned_qty if i == 0 else None,
                    tolerance_pct=proc.tolerance_pct if proc.tolerance_pct is not None else company_wastage,
                    input_unit=proc.input_unit,
                    output_unit=proc.output_unit, conversion_rule=proc.conversion_rule,
                    min_rate=proc.min_rate, max_rate=proc.max_rate, planned_rate=proc.planned_rate,
                    created_at=stage_time, updated_at=stage_time,
                )
                self.db.add(st)
                created_stages.append(st)
                # The lot's own copy of the style's sub-processes: from here on they are
                # edited and priced on the lot, and later style edits leave them alone.
                for sub in sorted(proc.sub_processes, key=lambda x: x.seq):
                    st.sub_processes.append(ProductionStageSubProcess(
                        company_id=company_id, style_sub_process_id=sub.id, seq=sub.seq, name=sub.name,
                        min_rate=sub.min_rate, max_rate=sub.max_rate, planned_rate=sub.planned_rate,
                        created_at=stage_time, updated_at=stage_time, created_by=user_id,
                    ))
                # Trims belong to the stage of the process they're used in.
                for lot_trim in trims_by_process_seq.get(proc.seq, []):
                    lot_trim.stage = st
        else:
            # No Style (or Style has no configured workflow) — fall back to
            # the generic garment-production stages so the LOT is still usable.
            default_stages = [
                ("cutting", "Cutting"), ("making", "Making"),
                ("finishing", "Finishing"), ("qc", "QC / Checking"),
                ("packing", "Packing"),
            ]
            for i, (stype, sname) in enumerate(default_stages):
                stage_time = now + timedelta(milliseconds=i)
                st = ProductionStage(
                    production_lot_id=lot.id, stage_type=stype, stage_name=sname,
                    planned_qty=body.planned_qty if i == 0 else None,
                    created_at=stage_time, updated_at=stage_time,
                )
                self.db.add(st)
                created_stages.append(st)

        await self.db.flush()

        # Size-wise detail (Phase 9): one ProductionStageSize row per
        # (stage, size) — only the first stage starts with a real input_qty
        # (mirroring the aggregate planned_qty rule above); later stages
        # start at 0 and are filled in as work actually reaches them.
        if resolved_size_qty:
            for i, st in enumerate(created_stages):
                for size_id, qty in resolved_size_qty.items():
                    self.db.add(ProductionStageSize(
                        production_stage_id=st.id, size_id=size_id,
                        input_qty=qty if i == 0 else 0, updated_at=now,
                    ))
            # This session has autoflush disabled (app/db/session.py) — without
            # an explicit flush here, the rows just added above are invisible
            # to the selectinload below (and to any other query), not just
            # stale-cached.
            await self.db.flush()
        await self.fill_lot_materials_from_style(lot.id, company_id, copy_new_style_lines=False)
        result = await self.db.execute(
            select(ProductionLot).where(ProductionLot.id == lot.id).options(*_LOT_FULL_LOADS)
        )
        return result.scalar_one()

    async def _copy_style_materials(
        self, lot_id: UUID, style: Style, resolved_size_qty: dict[UUID, int],
        planned_total: int, now: datetime, *,
        skip: set[UUID] = frozenset(), existing_fabrics: dict[UUID, "LotFabric"] | None = None,
    ) -> dict[int | None, list[LotTrim]]:
        """Copy the Style's trims, packing, fabric and yarn requirements onto a
        lot, scaled to its plan. `skip` holds style row ids the lot already
        has (so a later Auto-fill only adds what's new on the style), and
        `existing_fabrics` the lot's fabric rows by style fabric, for yarns
        to hang off. Returns the new trims by the process seq they're used in.
        """
        trims_by_process_seq: dict[int | None, list[LotTrim]] = {}
        # Snapshot Style Trims / Packing Materials (§21: "fetched automatically
        # when the Production Lot is created"). Trims with a size-wise
        # breakdown are summed against this LOT's resolved per-size plan;
        # flat trims and packing materials scale off the LOT's total
        # planned_qty. Either way scaled by excess_pct when set.
        for tr in style.trims:
            if tr.id in skip:
                continue
            if tr.size_breakdown:
                base_qty = sum(
                    float(sb.quantity) * resolved_size_qty.get(sb.size_id, 0)
                    for sb in tr.size_breakdown
                )
            else:
                base_qty = float(tr.quantity) * planned_total if tr.quantity is not None else None
            planned_qty = None
            if base_qty is not None:
                excess_mult = 1 + float(tr.excess_pct) / 100 if tr.excess_pct is not None else 1
                planned_qty = Decimal(str(base_qty * excess_mult))
            lot_trim = LotTrim(
                production_lot_id=lot_id, style_trim_id=tr.id, trim_name=tr.trim_name,
                unit=tr.unit, category=tr.category, trim_type=tr.trim_type,
                planned_qty=planned_qty, created_at=now,
            )
            self.db.add(lot_trim)
            trims_by_process_seq.setdefault(tr.process_seq, []).append(lot_trim)

        for pm in style.packing_materials:
            if pm.id in skip:
                continue
            if pm.category == "Sizable" and pm.size_materials:
                # A different material for each size, at the same quantity per piece.
                excess_mult = 1 + float(pm.excess_pct) / 100 if pm.excess_pct is not None else 1
                for sm in pm.size_materials:
                    pieces = resolved_size_qty.get(sm.size_id, 0)
                    self.db.add(LotPackingMaterial(
                        production_lot_id=lot_id, style_packing_material_id=pm.id, size_id=sm.size_id,
                        material_name=sm.material_name, product_id=sm.product_id, unit=pm.unit,
                        consumption_stage=pm.consumption_stage,
                        planned_qty=Decimal(str(float(pm.quantity) * pieces * excess_mult)) if pm.quantity is not None else None,
                        created_at=now,
                    ))
                continue
            planned_qty = None
            if pm.quantity is not None:
                base_qty = float(pm.quantity) * planned_total
                excess_mult = 1 + float(pm.excess_pct) / 100 if pm.excess_pct is not None else 1
                planned_qty = Decimal(str(base_qty * excess_mult))
            self.db.add(LotPackingMaterial(
                production_lot_id=lot_id, style_packing_material_id=pm.id, material_name=pm.material_name,
                product_id=pm.product_id, unit=pm.unit, consumption_stage=pm.consumption_stage,
                planned_qty=planned_qty, created_at=now,
            ))

        # Fabric / Yarn requirement snapshot (Phase 6 — BOM Consolidation):
        # same size-breakdown-aware scaling as trims above. A yarn's
        # planned_qty is its consumption_pct share of its parent fabric's
        # own planned_qty (see LotYarn docstring) — computed after the
        # fabric loop so the parent's quantity already exists.
        lot_fabric_by_style_fabric: dict[UUID, LotFabric] = dict(existing_fabrics or {})
        for fb in style.fabrics:
            if fb.id in skip:
                continue
            if fb.size_breakdown:
                base_qty = sum(
                    float(sb.quantity) * resolved_size_qty.get(sb.size_id, 0)
                    for sb in fb.size_breakdown
                )
            else:
                base_qty = float(fb.consumption) * planned_total if fb.consumption is not None else None
            planned_qty = None
            if base_qty is not None:
                excess_mult = 1 + float(fb.excess_pct) / 100 if fb.excess_pct is not None else 1
                planned_qty = Decimal(str(base_qty * excess_mult))
            planned_qty, lot_unit = _fabric_planned_in_kg(planned_qty, fb.unit)
            lf = LotFabric(
                production_lot_id=lot_id, style_fabric_id=fb.id, fabric_name=fb.fabric_name,
                style_part_id=fb.style_part_id, colour_id=fb.colour_id, source_type=fb.source_type,
                unit=lot_unit, planned_qty=planned_qty, created_at=now,
            )
            self.db.add(lf)
            await self.db.flush()
            lot_fabric_by_style_fabric[fb.id] = lf

        # Yarn isn't planned on a garment lot: a lot is made from fabric, and
        # fabric is made from yarn in Yarn to Fabric Production.
        return trims_by_process_seq

    async def _sync_product_pricing(
        self, lot: ProductionLot, *, mrp: Decimal | None = None, cost_price: Decimal | None = None,
    ) -> None:
        """Push a value onto Product.mrp and/or Product.cost_price for every
        distinct product this lot actually produced, so Inventory > Products
        reflects real production economics without a separate manual step.
        """
        product_ids = {o.product_id for o in lot.outputs}
        if not product_ids or (mrp is None and cost_price is None):
            return
        result = await self.db.execute(select(Product).where(Product.id.in_(product_ids)))
        for product in result.scalars().all():
            if mrp is not None:
                product.mrp = mrp
            if cost_price is not None:
                product.cost_price = cost_price

    async def update_lot(self, lot_id: UUID, body: ProductionLotUpdate, company_id: UUID) -> ProductionLot | None:
        lot = await self.get_lot(lot_id, company_id)
        if not lot:
            return None
        updates = body.model_dump(exclude_unset=True)
        for f, v in updates.items():
            setattr(lot, f, v)
        if "target_sp" in updates:
            # % of selling value follows the lot's target price.
            for cost in lot.additional_costs:
                if cost.rate is not None and cost.basis == "percent":
                    cost.planned_amount = planned_cost(cost.basis, cost.rate, lot.planned_qty, lot.target_sp)
        lot.updated_at = datetime.now(timezone.utc)
        if "actual_selling_price" in updates and lot.actual_selling_price is not None:
            await self._sync_product_pricing(lot, mrp=lot.actual_selling_price)
        await self.db.flush()
        return lot

    # The LOT's own coarse status (item #8 of the 16-item request): Cutting
    # covers all making/finishing work before QC, Checking is QC, Packing is
    # packing — each bucket maps to the ProductionStage.stage_type values
    # already used for floor-level stage logging, so "is this phase done" is
    # read from stages the floor already records rather than a separate flag.
    _LOT_STATUS_FLOW: dict[str, str] = {"cutting": "checking", "checking": "packing", "packing": "completed"}
    _LOT_STAGE_BUCKETS: dict[str, set[str]] = {
        "cutting": {"cutting", "making", "finishing"},
        "checking": {"qc"},
        "packing": {"packing"},
    }

    def _lot_stage_gate(self, lot: ProductionLot) -> list[str]:
        """What's missing before `lot` can leave its current status — empty
        means clear to advance. Spec: "move to next stage only if every
        relevant area filled, otherwise popup should remind them."
        """
        bucket = self._LOT_STAGE_BUCKETS.get(lot.status)
        if bucket is None:
            return []
        relevant = [s for s in lot.stages if s.stage_type in bucket]
        if not relevant:
            return [f"No {lot.status} stage has been logged for this lot yet."]
        incomplete = [s for s in relevant if s.status not in ("completed", "skipped")]
        if incomplete:
            names = ", ".join(s.stage_name for s in incomplete)
            return [f"{len(incomplete)} {lot.status} stage(s) still in progress: {names}"]
        return []

    def _audit(
        self, *, company_id: UUID, production_lot_id: UUID, entity_type: str, entity_id: UUID,
        action: str, field_name: str | None, old_value, new_value, user_id: UUID | None,
    ) -> None:
        self.db.add(ProductionAuditLog(
            company_id=company_id, production_lot_id=production_lot_id,
            entity_type=entity_type, entity_id=entity_id, action=action, field_name=field_name,
            old_value=None if old_value is None else str(old_value)[:200],
            new_value=None if new_value is None else str(new_value)[:200],
            changed_by=user_id, changed_at=datetime.now(timezone.utc),
        ))

    async def list_audit_log(self, lot_id: UUID, company_id: UUID) -> list[ProductionAuditLog]:
        result = await self.db.execute(
            select(ProductionAuditLog)
            .where(ProductionAuditLog.production_lot_id == lot_id, ProductionAuditLog.company_id == company_id)
            .order_by(ProductionAuditLog.changed_at.desc())
        )
        return result.scalars().all()

    async def advance_lot_status(
        self, lot_id: UUID, company_id: UUID, new_status: str, user_id: UUID | None = None,
        reason: str | None = None,
    ) -> ProductionLot | None:
        lot = await self.get_lot(lot_id, company_id)
        if not lot:
            return None
        if new_status not in self._LOT_STATUS_FLOW.values() and new_status not in ("cancelled", "completed"):
            return None
        if (new_status == "completed" and lot.status not in ("packing", "completed", "cancelled")
                and any(r.short_qty > 0 for r in await self.sku_progress(lot))):
            # Completing before packing with pieces still short is closing
            # early, so it needs what Close early needs: a reason (H10,
            # 2026-12-22). A lot whose every planned SKU is in may complete
            # from any step, as an early-sent lot does.
            # With a reason it is closed early (stages nobody started are
            # skipped, the reason is kept); that also overrides the SKU check.
            if (reason or "").strip():
                return await self.close_lot_early(lot_id, reason, company_id, user_id)
            # Without one: a lot with early dispatches falls to the SKU check
            # below, which lists the short SKUs; any other lot is refused here.
            if not lot.dispatches:
                raise BusinessRulesError(
                    "REASON_REQUIRED",
                    f"This lot is at {lot.status} and not every planned piece is in. "
                    "Give a reason to close it early, or advance it step by step.")
        if new_status != "cancelled" and self._LOT_STATUS_FLOW.get(lot.status) == new_status:
            missing = self._lot_stage_gate(lot)
            if missing:
                raise BusinessRulesError("STAGE_INCOMPLETE", missing[0])
        if new_status == "completed" and lot.status != "completed" and lot.dispatches:
            # Some SKUs went early: the lot stays open until every SKU is in.
            short = [r for r in await self.sku_progress(lot) if r.short_qty > 0]
            if short:
                listed = ", ".join(f"{r.sku or 'SKU'} ({_qty_text(r.received_qty)} of {r.planned_qty})" for r in short[:6])
                more = f" and {len(short) - 6} more" if len(short) > 6 else ""
                raise BusinessRulesError(
                    "SKUS_SHORT",
                    f"{len(short)} SKU{'s are' if len(short) != 1 else ' is'} still short: {listed}{more}. "
                    "Record or send them, or use Close early.")
        old_status = lot.status
        lot.status = new_status
        lot.updated_at = datetime.now(timezone.utc)
        if new_status == "completed":
            lot.closed_at = datetime.now(timezone.utc)
        if old_status != new_status:
            self._audit(company_id=company_id, production_lot_id=lot.id, entity_type="production_lot",
                        entity_id=lot.id, action="status_changed", field_name="status",
                        old_value=old_status, new_value=new_status, user_id=user_id)
        await self.db.flush()
        return lot

    async def close_lot_early(
        self, lot_id: UUID, reason: str, company_id: UUID, user_id: UUID | None = None,
    ) -> ProductionLot | None:
        """Closes a lot before every stage is done (an urgent dispatch, an
        order cut short). Stages nobody started are marked skipped; stages
        with work keep what was recorded. The reason stays on the lot."""
        lot = await self.get_lot(lot_id, company_id)
        if not lot:
            return None
        reason = (reason or "").strip()
        if not reason:
            raise ValueError("Give a reason for closing this lot early.")
        if lot.status in ("completed", "cancelled"):
            raise ValueError(f"This lot is already {lot.status}.")
        now = datetime.now(timezone.utc)
        for st in lot.stages:
            if st.status == "pending" and not _stage_has_activity(st) and st.output_qty == 0:
                st.status = "skipped"
                st.skip_reason = "Lot closed early"
                st.updated_at = now
        old_status = lot.status
        lot.status = "completed"
        lot.closed_at = now
        lot.closed_early_reason = reason
        lot.updated_at = now
        self._audit(company_id=company_id, production_lot_id=lot.id, entity_type="production_lot",
                    entity_id=lot.id, action="closed_early", field_name="status",
                    old_value=old_status, new_value=f"completed — {reason}", user_id=user_id)
        await self.db.flush()
        return lot

    async def reopen_lot(self, lot_id: UUID, company_id: UUID, user_id: UUID | None = None) -> ProductionLot | None:
        """Reopen a cancelled/completed lot back to Cutting."""
        lot = await self.get_lot(lot_id, company_id)
        if not lot:
            return None
        if lot.status not in ("cancelled", "completed"):
            raise ValueError(f"Only a cancelled or completed lot can be reopened (this one is {lot.status}).")
        old_status = lot.status
        lot.status = "cutting"
        lot.closed_at = None
        lot.closed_early_reason = None
        lot.updated_at = datetime.now(timezone.utc)
        self._audit(company_id=company_id, production_lot_id=lot.id, entity_type="production_lot",
                    entity_id=lot.id, action="reopened", field_name="status",
                    old_value=old_status, new_value="cutting", user_id=user_id)
        await self.db.flush()
        return lot

    async def delete_lot(self, lot_id: UUID, company_id: UUID) -> bool:
        """Delete a lot. Refused when real inventory movement has already been
        recorded against it (Material Issues consume raw material, Outputs
        receive finished goods) — that accounting trail must not be erased;
        cancel the lot instead. Stages/challans/entries/additional costs/fabric
        processing never touch inventory, so they cascade-delete safely.
        """
        lot = await self.get_lot(lot_id, company_id)
        if not lot:
            return False
        if lot.material_issues or lot.outputs:
            raise ValueError(
                "Cannot delete a lot with recorded Material Issues or Production Output — "
                "cancel it instead to preserve the inventory trail."
            )
        await self.db.delete(lot)
        await self.db.flush()
        return True

    # ── Stages ─────────────────────────────────────────────────────────────

    async def _next_stage(self, stage: ProductionStage) -> ProductionStage | None:
        """The stage immediately after `stage` in its lot, ordered by
        created_at — the same ordering used everywhere else for display.
        """
        result = await self.db.execute(
            select(ProductionStage)
            .where(
                ProductionStage.production_lot_id == stage.production_lot_id,
                ProductionStage.created_at > stage.created_at,
            )
            .order_by(ProductionStage.created_at)
            .limit(1)
        )
        return result.scalar_one_or_none()

    async def _propagate_to_next_stage(self, stage: ProductionStage) -> None:
        """Push `stage`'s actual accepted output into the immediately-following
        stage's planned_qty — the core stage-to-stage quantity flow rule: the
        next stage plans against what was actually accepted from the previous
        one, never the LOT's original planned quantity.
        """
        if stage.status == "skipped":
            qty = stage.planned_qty
        elif _stage_has_activity(stage) or stage.output_qty > 0:
            qty = _stage_accepted_qty(stage)
        else:
            qty = None   # nothing has come out of this stage yet
        nxt = await self._next_stage(stage)
        # A skipped stage hands on what it was planned to receive, unchanged.
        while nxt is not None:
            nxt.planned_qty = qty
            nxt.updated_at = datetime.now(timezone.utc)
            if nxt.status != "skipped":
                break
            nxt = await self._next_stage(nxt)

    async def add_stage(self, lot_id: UUID, body: StageCreate, company_id: UUID) -> ProductionStage | None:
        lot_result = await self.db.execute(
            select(ProductionLot).where(ProductionLot.id == lot_id, ProductionLot.company_id == company_id)
        )
        lot = lot_result.scalar_one_or_none()
        if not lot:
            return None
        if lot.status in ("completed", "cancelled"):
            raise ValueError(f"Cannot add a stage to a {lot.status} lot")
        now = datetime.now(timezone.utc)

        # Stages are ordered by created_at. A stage added "after" another one
        # takes a timestamp between that stage and the next; otherwise it
        # joins the end of the chain.
        stages = (await self.db.execute(
            select(ProductionStage).where(ProductionStage.production_lot_id == lot_id)
            .order_by(ProductionStage.created_at)
        )).scalars().all()
        prev_stage = stages[-1] if stages else None
        created_at = now
        if body.after_stage_id is not None:
            idx = next((i for i, st in enumerate(stages) if st.id == body.after_stage_id), None)
            if idx is None:
                raise ValueError("The stage to insert after isn't on this lot")
            prev_stage = stages[idx]
            following = stages[idx + 1:]
            if following:
                gap = following[0].created_at - prev_stage.created_at
                if gap < timedelta(microseconds=2):
                    # No room left between them: push the later stages back.
                    for st in following:
                        st.created_at = st.created_at + timedelta(milliseconds=1)
                    gap = following[0].created_at - prev_stage.created_at
                created_at = prev_stage.created_at + gap / 2
        if prev_stage is not None and prev_stage.status == "completed" and body.after_stage_id is not None:
            later_done = [st.stage_name for st in stages if st.created_at > prev_stage.created_at and st.status == "completed"]
            if later_done:
                raise ValueError(f"Can't insert here — later stage(s) already completed: {', '.join(later_done)}")

        planned_qty = body.planned_qty
        if planned_qty is None:
            # Inherit the previous stage's actual accepted output (or what a
            # skipped one was planned to receive), same rule as any other
            # stage-to-stage handoff.
            if prev_stage is not None:
                if prev_stage.status == "skipped":
                    planned_qty = prev_stage.planned_qty
                else:
                    accepted = _stage_accepted_qty(prev_stage)
                    planned_qty = accepted if accepted > 0 else None
            else:
                planned_qty = lot.planned_qty

        stage = ProductionStage(
            production_lot_id=lot_id, stage_type=body.stage_type, stage_name=body.stage_name,
            planned_qty=planned_qty, assignment_type=body.assignment_type,
            vendor_id=body.vendor_id, worker_id=body.worker_id,
            rate_per_pc=body.rate_per_pc, notes=body.notes,
            created_at=created_at, updated_at=now,
        )
        self.db.add(stage)
        await self.db.flush()
        result = await self.db.execute(
            select(ProductionStage)
            .where(ProductionStage.id == stage.id)
            .options(*_STAGE_OUT_LOADS)
        )
        return result.scalar_one()

    async def default_wastage_pct(self, company_id: UUID) -> Decimal:
        """The company's Fabric Variance % (Company Settings): its default wastage tolerance."""
        v = (await self.db.execute(select(Company.fabric_variance_pct).where(Company.id == company_id))).scalar()
        return Decimal(str(v)) if v is not None else DEFAULT_WASTAGE_PCT

    async def fabric_blockers(self, lot: ProductionLot) -> list[str]:
        """Why garment work can't start on this lot yet (spec §33). Empty
        list = fabric-ready, or the lot has no style and so nothing to gate.
        """
        if not lot.style_id:
            return []
        style = (await self.db.execute(select(Style).where(Style.id == lot.style_id))).scalar_one_or_none()
        if not style:
            return []
        has_config = (await self.db.execute(
            select(func.count(StyleFabric.id)).where(StyleFabric.style_id == style.id)
        )).scalar_one() > 0
        issued = (await self.db.execute(
            select(func.coalesce(func.sum(MaterialIssueItem.issued_qty), 0))
            .join(MaterialIssue, MaterialIssue.id == MaterialIssueItem.material_issue_id)
            .join(Product, Product.id == MaterialIssueItem.product_id)
            .where(MaterialIssue.production_lot_id == lot.id, Product.product_type == "fabric")
        )).scalar_one()
        processed = (await self.db.execute(
            select(func.count(FabricProcessingEntry.id)).where(
                FabricProcessingEntry.production_lot_id == lot.id,
                FabricProcessingEntry.status == "completed",
            )
        )).scalar_one()
        result = business_rules.validate_fabric_ready(
            has_fabric_config=has_config, fabric_source=style.fabric_source,
            fabric_issued_qty=Decimal(issued), completed_fabric_processing=processed,
        )
        return [] if result.valid else [result.reason]

    async def _require_fabric_ready(self, lot_id: UUID) -> None:
        lot = (await self.db.execute(select(ProductionLot).where(ProductionLot.id == lot_id))).scalar_one()
        blockers = await self.fabric_blockers(lot)
        if blockers:
            raise BusinessRulesError("fabric_not_ready", blockers[0])

    async def add_stage_entry(
        self, stage_id: UUID, body: StageEntryCreate, user_id: UUID, *, company_id: UUID | None = None,
    ) -> ProductionStageEntry:
        q = select(ProductionStage).where(ProductionStage.id == stage_id).options(selectinload(ProductionStage.challans))
        if company_id is not None:
            # Only a stage of this company's own lot.
            q = q.join(ProductionLot, ProductionLot.id == ProductionStage.production_lot_id).where(ProductionLot.company_id == company_id)
        stage = (await self.db.execute(q)).scalar_one_or_none()
        if company_id is not None and stage is None:
            raise BusinessRulesError("NOT_FOUND", "Stage not found")
        pieces_in = body.pieces_in
        if stage is not None and stage.stage_type == "cutting":
            # Cutting takes fabric in by weight and gives pieces out, so its
            # pieces "in" are simply the pieces it cut: good plus rejected.
            pieces_in = body.pieces_out + body.rejected + body.missing
        if pieces_in > 0 and stage is not None:
            await self._require_fabric_ready(stage.production_lot_id)
        now = datetime.now(timezone.utc)
        # Cutting's leftover fabric: what's left of the fabric that went in,
        # either back to the warehouse or written off. What was used is the rest.
        output_weight_kg, wastage_kg = body.output_weight_kg, body.wastage_kg
        balance_kg = body.balance_kg if body.balance_kg else None
        if balance_kg is not None:
            if stage is None or stage.stage_type != "cutting":
                raise QuantityValidationError("Leftover fabric is recorded on cutting entries only.")
            if balance_kg < 0:
                raise QuantityValidationError("Leftover fabric can't be negative.")
            if body.input_weight_kg is None or balance_kg > body.input_weight_kg:
                raise QuantityValidationError("Leftover fabric can't be more than the fabric that went in.")
            if body.balance_action is None:
                raise QuantityValidationError("Choose whether the leftover fabric goes back to the warehouse or is waste.")
            if output_weight_kg is None:
                output_weight_kg = body.input_weight_kg - balance_kg
            if body.balance_action == "waste":
                wastage_kg = (wastage_kg or Decimal("0")) + balance_kg
        if body.input_weight_kg is not None and output_weight_kg is not None and balance_kg is None:
            remainder = body.input_weight_kg - output_weight_kg
            classified = (wastage_kg or Decimal("0")) + (body.recoverable_kg or Decimal("0"))
            if classified > remainder:
                raise QuantityValidationError(
                    f"Wastage + Recoverable ({classified} kg) cannot exceed the unaccounted "
                    f"remainder (input - output = {remainder} kg) for this entry."
                )
        entry = ProductionStageEntry(
            stage_id=stage_id, entry_date=body.entry_date,
            pieces_in=pieces_in, pieces_out=body.pieces_out, rejected=body.rejected, missing=body.missing,
            balance_kg=balance_kg, balance_action=body.balance_action if balance_kg is not None else None,
            input_weight_kg=body.input_weight_kg, output_weight_kg=output_weight_kg,
            wastage_kg=wastage_kg, recoverable_kg=body.recoverable_kg,
            operator=body.operator, machine=body.machine, notes=body.notes,
            created_at=now, created_by=user_id,
        )
        self.db.add(entry)
        await self.db.flush()

        # Roll up to stage totals
        if stage:
            new_input = stage.input_qty + pieces_in
            new_output = stage.output_qty + body.pieces_out
            if new_output > new_input:
                raise QuantityValidationError(
                    "Output quantity cannot exceed input quantity for this stage "
                    f"(would be {new_output} out of {new_input} in)."
                )
            # Across this stage's entries, good + rejected + missing can't exceed what came in.
            sums = (await self.db.execute(select(
                func.coalesce(func.sum(ProductionStageEntry.pieces_in), 0), func.coalesce(func.sum(ProductionStageEntry.pieces_out), 0),
                func.coalesce(func.sum(ProductionStageEntry.rejected), 0), func.coalesce(func.sum(ProductionStageEntry.missing), 0),
            ).where(ProductionStageEntry.stage_id == stage.id))).one()
            if sums[1] + sums[2] + sums[3] > sums[0]:
                raise QuantityValidationError(
                    f"Good + rejected + missing ({sums[1] + sums[2] + sums[3]}) can't be more than the {sums[0]} pieces "
                    f"recorded in at {stage.stage_name}.")
            if body.missing > 0:
                accounted = new_output + stage.rejected_qty + body.rejected + stage.missing_qty + body.missing
                if accounted > new_input:
                    raise QuantityValidationError(
                        f"Out + rejected + missing ({accounted}) can't be more than the {new_input} pieces that came in."
                    )
            stage.input_qty = new_input
            stage.output_qty = new_output
            stage.rejected_qty += body.rejected
            stage.missing_qty += body.missing
            if body.input_weight_kg is not None:
                stage.input_weight_kg = (stage.input_weight_kg or Decimal("0")) + body.input_weight_kg
            if output_weight_kg is not None:
                stage.output_weight_kg = (stage.output_weight_kg or Decimal("0")) + output_weight_kg
            if wastage_kg is not None:
                stage.wastage_kg = (stage.wastage_kg or Decimal("0")) + wastage_kg
            if body.recoverable_kg is not None:
                stage.recoverable_kg = (stage.recoverable_kg or Decimal("0")) + body.recoverable_kg
            stage.updated_at = now
            if stage.status == "pending" and pieces_in > 0:
                stage.status = "in_progress"
                stage.started_at = now
            if stage.rate_per_pc is not None or any(c.bill_amount for c in stage.challans):
                stage.bill_amount = _stage_actual_cost(stage)
            await self._propagate_to_next_stage(stage)
            if balance_kg is not None and body.balance_action == "return":
                await self._return_leftover_fabric(stage.production_lot_id, balance_kg, body.entry_date, user_id)

        await self.db.flush()
        return entry

    async def _return_leftover_fabric(self, lot_id: UUID, kg: Decimal, on: date, user_id: UUID) -> None:
        """Books leftover cutting fabric back into stock as a return against
        the lot's fabric issue slips (issued in kg), newest first, so the lot
        and the warehouse both see it and it can go to a future lot."""
        company_id = (await self.db.execute(
            select(ProductionLot.company_id).where(ProductionLot.id == lot_id)
        )).scalar_one()
        items = (await self.db.execute(
            select(MaterialIssueItem)
            .join(MaterialIssue, MaterialIssue.id == MaterialIssueItem.material_issue_id)
            .join(Product, Product.id == MaterialIssueItem.product_id)
            .join(Unit, Unit.id == MaterialIssueItem.unit_id)
            .where(
                MaterialIssue.production_lot_id == lot_id, MaterialIssue.status != "cancelled",
                Product.product_type == "fabric", func.lower(Unit.abbreviation).in_(("kg", "kgs")),
            )
            .order_by(MaterialIssue.issue_date.desc(), MaterialIssue.created_at.desc())
        )).scalars().all()
        def unreturned(item: MaterialIssueItem) -> Decimal:
            return item.issued_qty - (item.used_qty or 0) - (item.returned_qty or 0) - (item.wastage_qty or 0)

        available = sum((max(unreturned(i), Decimal("0")) for i in items), Decimal("0"))
        if kg > available:
            raise QuantityValidationError(
                f"Only {available.normalize()} kg of the fabric issued to this lot (in kg) is still unreturned, "
                f"so {kg.normalize()} kg can't go back to the warehouse. Issue the fabric first, or mark the leftover as waste."
            )
        remaining = kg
        for item in items:
            take = min(unreturned(item), remaining)
            if take <= 0:
                continue
            await self.record_mis_item_return(
                item.id,
                MISItemReturnUpdate(returned_qty=(item.returned_qty or Decimal("0")) + take,
                                    notes=f"Leftover after cutting, {on.isoformat()}"),
                company_id, user_id,
            )
            remaining -= take
            if remaining <= 0:
                break

    # Stage fields worth an audit row when they change — status and the
    # assignment/quantity corrections; stage_name/notes edits are cosmetic.
    _AUDITED_STAGE_FIELDS = ("status", "assignment_type", "vendor_id", "worker_id", "rate_per_pc",
                             "planned_qty", "sent_qty", "received_qty", "rejected_qty")

    async def update_stage(
        self, stage_id: UUID, body: StageUpdate, company_id: UUID, user_id: UUID | None = None,
    ) -> ProductionStage | None:
        result = await self.db.execute(
            select(ProductionStage)
            .join(ProductionLot, ProductionLot.id == ProductionStage.production_lot_id)
            .where(ProductionStage.id == stage_id, ProductionLot.company_id == company_id)
            .options(*_STAGE_OUT_LOADS)
        )
        stage = result.scalar_one_or_none()
        if not stage:
            return None

        updates = body.model_dump(exclude_unset=True)
        if "rate_per_pc" in updates and updates["rate_per_pc"] != stage.rate_per_pc and _rated_sub_processes(stage):
            raise QuantityValidationError(
                f"{stage.stage_name}'s rate is the total of its sub-process rates; change those instead."
            )

        # Stages are completed in order: a stage can't be completed while an
        # earlier one is still open, and a completed stage can't be reopened
        # once a later one has been completed on top of it.
        new_status = updates.get("status")
        if new_status and new_status != stage.status:
            siblings = (await self.db.execute(
                select(ProductionStage.stage_name, ProductionStage.status, ProductionStage.created_at)
                .where(ProductionStage.production_lot_id == stage.production_lot_id, ProductionStage.id != stage.id)
            )).all()
            if new_status == "completed":
                open_before = [n for n, st, c in siblings if c < stage.created_at and st not in ("completed", "skipped")]
                if open_before:
                    raise QuantityValidationError(f"Complete the earlier stage(s) first: {', '.join(open_before)}.")
            elif new_status == "skipped":
                if _stage_has_activity(stage) or stage.output_qty > 0:
                    raise QuantityValidationError(
                        f"{stage.stage_name} already has work recorded — mark it completed instead of skipping it."
                    )
            elif stage.status in ("completed", "skipped"):
                done_after = [n for n, st, c in siblings if c > stage.created_at and st == "completed"]
                if done_after:
                    verb = "reopen" if stage.status == "completed" else "un-skip"
                    raise QuantityValidationError(f"Can't {verb} — later stage(s) already completed: {', '.join(done_after)}.")
            if new_status != "skipped":
                updates["skip_reason"] = None

        # Validate any correction to sent/received/rejected as one consistent
        # set (§7 — editing a stage must not create impossible quantities):
        # received + rejected must never exceed sent.
        quantity_touched = any(k in updates for k in ("sent_qty", "received_qty", "rejected_qty"))
        new_sent = updates.get("sent_qty", stage.sent_qty)
        new_received = updates.get("received_qty", stage.received_qty)
        new_rejected = updates.get("rejected_qty", stage.rejected_qty)
        if stage.assignment_type and quantity_touched and new_received + new_rejected > new_sent:
            raise QuantityValidationError(
                f"Received ({new_received}) + Rejected ({new_rejected}) cannot exceed Sent OUT ({new_sent})."
            )

        for field, val in updates.items():
            old = getattr(stage, field)
            if field in self._AUDITED_STAGE_FIELDS and old != val:
                self._audit(company_id=company_id, production_lot_id=stage.production_lot_id,
                            entity_type="production_stage", entity_id=stage.id,
                            action="status_changed" if field == "status" else "corrected",
                            field_name=f"{stage.stage_name}.{field}", old_value=old, new_value=val, user_id=user_id)
            setattr(stage, field, val)
        stage.updated_at = datetime.now(timezone.utc)
        if stage.rate_per_pc is not None or any(c.bill_amount for c in stage.challans):
            stage.bill_amount = _stage_actual_cost(stage)
        if {"sent_qty", "received_qty", "rejected_qty", "assignment_type", "status"} & updates.keys():
            await self._propagate_to_next_stage(stage)
        await self.db.flush()
        return stage

    # ── Stage sub-processes (operations) ─────────────────────────────────────

    async def _stage_for_edit(self, stage_id: UUID, company_id: UUID) -> ProductionStage | None:
        stage = (await self.db.execute(
            select(ProductionStage)
            .join(ProductionLot, ProductionLot.id == ProductionStage.production_lot_id)
            .where(ProductionStage.id == stage_id, ProductionLot.company_id == company_id)
            .options(*_STAGE_OUT_LOADS, selectinload(ProductionStage.production_lot))
        )).scalar_one_or_none()
        if stage and stage.production_lot.status in ("completed", "cancelled"):
            raise QuantityValidationError(f"The lot is {stage.production_lot.status}; its sub-processes can't be changed.")
        return stage

    @staticmethod
    def _check_sub_process(stage: ProductionStage, sp: ProductionStageSubProcess) -> None:
        """Band in order, a name used once per stage, and a reason for a rate outside the band."""
        if sp.min_rate is not None and sp.max_rate is not None and sp.min_rate > sp.max_rate:
            raise QuantityValidationError(f"{sp.name}: the minimum rate (₹{sp.min_rate}) is above the maximum (₹{sp.max_rate}).")
        if any(o is not sp and o.name.strip().lower() == sp.name.strip().lower() for o in stage.sub_processes):
            raise QuantityValidationError(f"{stage.stage_name} already has a sub-process called {sp.name}.")
        if _out_of_band(sp.rate_per_pc, sp.min_rate, sp.max_rate):
            if not (sp.rate_reason or "").strip() or len(sp.rate_reason.strip()) < 3:
                band = f"₹{sp.min_rate if sp.min_rate is not None else '—'}–₹{sp.max_rate if sp.max_rate is not None else '—'}"
                raise QuantityValidationError(
                    f"{sp.name}: ₹{sp.rate_per_pc} is outside its band ({band}). Give a reason to use it."
                )
        else:
            sp.rate_reason = None   # a reason only belongs to a rate outside the band

    def _sync_stage_rate(self, stage: ProductionStage, company_id: UUID, user_id: UUID | None, had_rated: bool) -> None:
        """The stage's rate per piece is the total of its sub-process rates once any has one;
        if the last one is cleared, the stage has no rate again. Its cost follows."""
        rated = _rated_sub_processes(stage)
        new_rate = sum((sp.rate_per_pc for sp in rated), Decimal("0")) if rated else (None if had_rated else stage.rate_per_pc)
        if new_rate != stage.rate_per_pc:
            self._audit(company_id=company_id, production_lot_id=stage.production_lot_id,
                        entity_type="production_stage", entity_id=stage.id, action="corrected",
                        field_name=f"{stage.stage_name}.rate_per_pc", old_value=stage.rate_per_pc,
                        new_value=new_rate, user_id=user_id)
            stage.rate_per_pc = new_rate
        if stage.rate_per_pc is not None or any(c.bill_amount for c in stage.challans):
            stage.bill_amount = _stage_actual_cost(stage)
        elif had_rated:
            stage.bill_amount = None
        stage.updated_at = datetime.now(timezone.utc)

    async def add_stage_sub_process(
        self, stage_id: UUID, body: StageSubProcessCreate, company_id: UUID, user_id: UUID,
    ) -> ProductionStage | None:
        stage = await self._stage_for_edit(stage_id, company_id)
        if not stage:
            return None
        had_rated = bool(_rated_sub_processes(stage))
        now = datetime.now(timezone.utc)
        sp = ProductionStageSubProcess(
            company_id=company_id, seq=max((x.seq for x in stage.sub_processes), default=-1) + 1,
            name=body.name, min_rate=body.min_rate, max_rate=body.max_rate, planned_rate=body.planned_rate,
            rate_per_pc=body.rate_per_pc, rate_reason=body.rate_reason,
            created_at=now, updated_at=now, created_by=user_id,
        )
        stage.sub_processes.append(sp)
        self._check_sub_process(stage, sp)
        self._sync_stage_rate(stage, company_id, user_id, had_rated)
        await self.db.flush()
        return stage

    async def update_stage_sub_process(
        self, stage_id: UUID, sub_process_id: UUID, body: StageSubProcessUpdate, company_id: UUID, user_id: UUID,
    ) -> ProductionStage | None:
        stage = await self._stage_for_edit(stage_id, company_id)
        sp = next((x for x in stage.sub_processes if x.id == sub_process_id), None) if stage else None
        if not sp:
            return None
        had_rated = bool(_rated_sub_processes(stage))
        for field, val in body.model_dump(exclude_unset=True).items():
            if field == "name" and val is None:
                continue
            setattr(sp, field, val)
        sp.updated_at = datetime.now(timezone.utc)
        self._check_sub_process(stage, sp)
        self._sync_stage_rate(stage, company_id, user_id, had_rated)
        await self.db.flush()
        return stage

    async def delete_stage_sub_process(
        self, stage_id: UUID, sub_process_id: UUID, company_id: UUID, user_id: UUID,
    ) -> ProductionStage | None:
        stage = await self._stage_for_edit(stage_id, company_id)
        sp = next((x for x in stage.sub_processes if x.id == sub_process_id), None) if stage else None
        if not sp:
            return None
        had_rated = bool(_rated_sub_processes(stage))
        stage.sub_processes.remove(sp)
        self._sync_stage_rate(stage, company_id, user_id, had_rated)
        await self.db.flush()
        return stage

    # ── Stage Challans (Job Work OUT/IN) ────────────────────────────────────

    async def create_challan(
        self, stage_id: UUID, body: StageChallanCreate, company_id: UUID, user_id: UUID,
    ) -> ProductionStageChallan | None:
        result = await self.db.execute(
            select(ProductionStage)
            .join(ProductionLot, ProductionLot.id == ProductionStage.production_lot_id)
            .where(ProductionStage.id == stage_id, ProductionLot.company_id == company_id)
        )
        stage = result.scalar_one_or_none()
        if not stage:
            return None
        if body.out_qty > 0:
            await self._require_fabric_ready(stage.production_lot_id)

        # Sent OUT cannot exceed what's actually available from the previous
        # stage (§3) — the stage's own planned_qty, kept in sync by
        # _propagate_to_next_stage.
        available = stage.planned_qty
        if available is None:
            raise QuantityValidationError(
                "Nothing available from the previous stage yet — its output hasn't been recorded."
            )
        if stage.sent_qty + body.out_qty > available:
            raise QuantityValidationError(
                f"Sending {body.out_qty} would total {stage.sent_qty + body.out_qty} sent, "
                f"exceeding the {available} available from the previous stage."
            )

        now = datetime.now(timezone.utc)
        challan_number = await self._next_challan_number(company_id)
        challan = ProductionStageChallan(
            production_stage_id=stage_id, challan_number=challan_number,
            vendor_id=body.vendor_id, worker_id=body.worker_id,
            out_date=body.out_date, out_qty=body.out_qty,
            expected_return_days=body.expected_return_days, notes=body.notes,
            created_at=now, created_by=user_id,
        )
        self.db.add(challan)

        if stage.assignment_type is None:
            stage.assignment_type = "internal_worker" if body.worker_id else "vendor"
        if stage.vendor_id is None and body.vendor_id:
            stage.vendor_id = body.vendor_id
        if stage.worker_id is None and body.worker_id:
            stage.worker_id = body.worker_id
        stage.sent_qty += body.out_qty
        if stage.status == "pending":
            stage.status = "in_progress"
            stage.started_at = now
        stage.updated_at = now

        await self.db.flush()
        return challan

    async def receive_challan(
        self, challan_id: UUID, body: StageChallanReceive, company_id: UUID,
    ) -> ProductionStageChallan | None:
        result = await self.db.execute(
            select(ProductionStageChallan)
            .join(ProductionStage, ProductionStage.id == ProductionStageChallan.production_stage_id)
            .join(ProductionLot, ProductionLot.id == ProductionStage.production_lot_id)
            .where(ProductionStageChallan.id == challan_id, ProductionLot.company_id == company_id)
            .options(selectinload(ProductionStageChallan.stage).selectinload(ProductionStage.challans))
        )
        challan = result.scalar_one_or_none()
        if not challan:
            return None
        if body.in_qty > challan.out_qty:
            raise QuantityValidationError(
                f"Received quantity ({body.in_qty}) cannot exceed the quantity sent out ({challan.out_qty})."
            )
        # Explicit rejected_qty distinguishes "rejected" from "still pending
        # with the vendor/worker" (§3) — default to the old fully-reconciled
        # behavior (out - in) when the caller omits it.
        missing_qty = body.missing_qty or 0
        if missing_qty < 0:
            raise QuantityValidationError("Missing can't be negative.")
        if challan.out_date and body.in_date < challan.out_date:
            raise QuantityValidationError(
                f"Pieces can't come back before they were sent ({body.in_date:%d/%m/%Y} is before {challan.out_date:%d/%m/%Y}).")
        rejected_qty = body.rejected_qty if body.rejected_qty is not None else (challan.out_qty - body.in_qty - missing_qty)
        pending_qty = challan.out_qty - body.in_qty - rejected_qty - missing_qty
        if pending_qty < 0:
            raise QuantityValidationError(
                f"Received ({body.in_qty}) + Rejected ({rejected_qty}) + Missing ({missing_qty}) "
                f"cannot exceed Sent OUT ({challan.out_qty})."
            )

        now = datetime.now(timezone.utc)
        challan.in_date = body.in_date
        challan.in_qty = body.in_qty
        challan.rejected_qty = rejected_qty
        challan.missing_qty = missing_qty or None
        challan.bill_amount = body.bill_amount
        if body.notes is not None:
            challan.notes = body.notes
        challan.status = "received" if pending_qty == 0 else "partial"
        challan.updated_at = now

        stage = challan.stage
        stage.received_qty += body.in_qty
        stage.rejected_qty += rejected_qty
        stage.missing_qty += missing_qty
        if stage.status == "pending":
            stage.status = "in_progress"
            stage.started_at = now
        stage.updated_at = now
        if stage.rate_per_pc is not None or any(c.bill_amount for c in stage.challans):
            stage.bill_amount = _stage_actual_cost(stage)
        await self._propagate_to_next_stage(stage)

        await self.db.flush()
        return challan

    # ── Internal Workers ──────────────────────────────────────────────────

    async def list_workers(self, company_id: UUID) -> list[InternalWorker]:
        result = await self.db.execute(
            select(InternalWorker)
            .where(InternalWorker.company_id == company_id, InternalWorker.is_active.is_(True))
            .order_by(InternalWorker.name)
        )
        return result.scalars().all()

    async def create_worker(self, body: InternalWorkerCreate, company_id: UUID, user_id: UUID) -> InternalWorker:
        name = (body.name or "").strip()
        if not name:
            raise BusinessRulesError("NAME_REQUIRED", "Name is required")
        existing = (await self.db.execute(
            select(InternalWorker).where(
                InternalWorker.company_id == company_id,
                func.lower(func.trim(InternalWorker.name)) == name.lower(),
            ).limit(1)
        )).scalar_one_or_none()
        if existing and existing.is_active:
            raise BusinessRulesError("DUPLICATE_NAME", f"A staff member / operator called “{name}” already exists")
        if existing:
            # Hidden from pickers while inactive — bring them back rather than duplicate.
            existing.is_active = True
            for field in ("phone", "role_title", "daily_rate"):
                if getattr(body, field) is not None:
                    setattr(existing, field, getattr(body, field))
            await self.db.flush()
            return existing
        worker = InternalWorker(
            company_id=company_id, name=name, phone=body.phone,
            role_title=body.role_title, daily_rate=body.daily_rate,
            created_at=datetime.now(timezone.utc), created_by=user_id,
        )
        self.db.add(worker)
        await self.db.flush()
        return worker

    async def update_challan_bill(
        self, challan_id: UUID, body: StageChallanBillUpdate, company_id: UUID,
    ) -> ProductionStageChallan | None:
        result = await self.db.execute(
            select(ProductionStageChallan)
            .join(ProductionStage, ProductionStage.id == ProductionStageChallan.production_stage_id)
            .join(ProductionLot, ProductionLot.id == ProductionStage.production_lot_id)
            .where(ProductionStageChallan.id == challan_id, ProductionLot.company_id == company_id)
        )
        challan = result.scalar_one_or_none()
        if not challan:
            return None
        challan.bill_received = body.bill_received
        challan.bill_received_date = body.bill_received_date
        if body.notes is not None:
            challan.notes = body.notes
        challan.updated_at = datetime.now(timezone.utc)
        await self.db.flush()
        return challan

    async def get_challan_for_document(self, challan_id: UUID, company_id: UUID) -> ProductionStageChallan | None:
        """Loads a job-work challan with the full stage -> lot -> style ->
        product -> hsn chain needed to render its Delivery Challan PDF
        (spec §17) - reuses the Style<->Product link from Phase 1 rather
        than duplicating HSN/GST onto the challan itself.
        """
        result = await self.db.execute(
            select(ProductionStageChallan)
            .join(ProductionStage, ProductionStage.id == ProductionStageChallan.production_stage_id)
            .join(ProductionLot, ProductionLot.id == ProductionStage.production_lot_id)
            .where(ProductionStageChallan.id == challan_id, ProductionLot.company_id == company_id)
            .options(
                selectinload(ProductionStageChallan.stage)
                .selectinload(ProductionStage.production_lot)
                .selectinload(ProductionLot.style)
                .selectinload(Style.product)
                .selectinload(Product.hsn),
            )
        )
        return result.scalar_one_or_none()

    # ── Fabric Processing (dyeing/printing) ─────────────────────────────────

    async def create_fabric_processing(
        self, lot_id: UUID, body: FabricProcessingCreate, company_id: UUID, user_id: UUID,
    ) -> FabricProcessingEntry | None:
        result = await self.db.execute(
            select(ProductionLot)
            .where(ProductionLot.id == lot_id, ProductionLot.company_id == company_id)
            .options(selectinload(ProductionLot.style).selectinload(Style.fabrics))
        )
        lot = result.scalar_one_or_none()
        if not lot:
            return None

        rate_per_kg = body.rate_per_kg
        if rate_per_kg is None and lot.style and len(lot.style.fabrics) == 1:
            fabric = lot.style.fabrics[0]
            rate_per_kg = fabric.dyeing_rate if body.process_type == "dyeing" else (
                fabric.printing_rate if body.process_type == "printing" else None
            )

        now = datetime.now(timezone.utc)
        entry = FabricProcessingEntry(
            production_lot_id=lot_id, process_type=body.process_type, vendor_id=body.vendor_id,
            in_date=body.in_date, input_kg=body.input_kg, rate_per_kg=rate_per_kg,
            notes=body.notes, created_at=now, created_by=user_id,
        )
        self.db.add(entry)
        await self.db.flush()
        return entry

    async def complete_fabric_processing(
        self, entry_id: UUID, body: FabricProcessingComplete, company_id: UUID,
    ) -> FabricProcessingEntry | None:
        result = await self.db.execute(
            select(FabricProcessingEntry)
            .join(ProductionLot, ProductionLot.id == FabricProcessingEntry.production_lot_id)
            .where(FabricProcessingEntry.id == entry_id, ProductionLot.company_id == company_id)
        )
        entry = result.scalar_one_or_none()
        if not entry:
            return None

        # No OUT≤IN guard here, deliberately — §47.5: dyeing/printing can
        # legitimately GAIN weight (absorbed dye/moisture); a decrease is equally
        # valid (shrinkage/wastage). Both are simply recorded, never rejected.
        if entry.in_date and body.out_date < entry.in_date:
            raise BusinessRulesError("BAD_DATE", f"The fabric can't come back before it went out ({body.out_date:%d/%m/%Y} is before {entry.in_date:%d/%m/%Y})")
        entry.out_date = body.out_date
        entry.output_kg = body.output_kg
        entry.gain_loss_kg = body.output_kg - entry.input_kg
        entry.bill_amount = body.bill_amount
        if body.notes is not None:
            entry.notes = body.notes
        entry.status = "completed"
        entry.updated_at = datetime.now(timezone.utc)
        await self.db.flush()
        return entry

    async def update_fabric_processing(
        self, entry_id: UUID, body: FabricProcessingUpdate, company_id: UUID,
    ) -> FabricProcessingEntry | None:
        """Correct any field after the fact (§47.5 — a gain or loss is data to
        record accurately, not to lock in as soon as it's first entered).
        """
        result = await self.db.execute(
            select(FabricProcessingEntry)
            .join(ProductionLot, ProductionLot.id == FabricProcessingEntry.production_lot_id)
            .where(FabricProcessingEntry.id == entry_id, ProductionLot.company_id == company_id)
        )
        entry = result.scalar_one_or_none()
        if not entry:
            return None
        fields = body.model_dump(exclude_unset=True)
        in_d, out_d = fields.get("in_date", entry.in_date), fields.get("out_date", entry.out_date)
        if in_d and out_d and out_d < in_d:
            raise BusinessRulesError("BAD_DATE", f"The fabric can't come back before it went out ({out_d:%d/%m/%Y} is before {in_d:%d/%m/%Y})")
        for field, val in fields.items():
            setattr(entry, field, val)
        if entry.output_kg is not None:
            entry.gain_loss_kg = entry.output_kg - entry.input_kg
        entry.updated_at = datetime.now(timezone.utc)
        await self.db.flush()
        return entry

    async def add_lot_additional_cost(
        self, lot_id: UUID, body: LotAdditionalCostCreate, company_id: UUID,
    ) -> LotAdditionalCost | None:
        lot = (await self.db.execute(
            select(ProductionLot).where(ProductionLot.id == lot_id, ProductionLot.company_id == company_id)
        )).scalar_one_or_none()
        if not lot:
            return None
        basis = normalize_cost_basis(body.basis)
        planned = (
            planned_cost(basis, body.rate, lot.planned_qty, lot.target_sp)
            if body.rate is not None else body.planned_amount
        )
        cost = LotAdditionalCost(
            production_lot_id=lot_id, cost_type=body.cost_type, description=body.description,
            planned_amount=planned, rate=body.rate, actual_amount=body.actual_amount, basis=basis, tds_pct=body.tds_pct,
            party_vendor_id=body.party_vendor_id, notes=body.notes, created_at=datetime.now(timezone.utc),
        )
        self.db.add(cost)
        await self.db.flush()
        return cost

    async def delete_lot_additional_cost(self, cost_id: UUID, company_id: UUID) -> bool:
        cost = (await self.db.execute(
            select(LotAdditionalCost)
            .join(ProductionLot, ProductionLot.id == LotAdditionalCost.production_lot_id)
            .where(LotAdditionalCost.id == cost_id, ProductionLot.company_id == company_id)
        )).scalar_one_or_none()
        if not cost:
            return False
        await self.db.delete(cost)
        await self.db.flush()
        return True

    async def update_lot_additional_cost(
        self, cost_id: UUID, body: LotAdditionalCostUpdate, company_id: UUID,
    ) -> LotAdditionalCost | None:
        result = await self.db.execute(
            select(LotAdditionalCost)
            .join(ProductionLot, ProductionLot.id == LotAdditionalCost.production_lot_id)
            .where(LotAdditionalCost.id == cost_id, ProductionLot.company_id == company_id)
        )
        cost = result.scalar_one_or_none()
        if not cost:
            return None
        for field, val in body.model_dump(exclude_unset=True).items():
            setattr(cost, field, val)
        cost.updated_at = datetime.now(timezone.utc)
        await self.db.flush()
        return cost

    async def update_lot_trim_actual(
        self, trim_id: UUID, body: LotTrimActualUpdate, company_id: UUID,
    ) -> LotTrim | None:
        result = await self.db.execute(
            select(LotTrim)
            .join(ProductionLot, ProductionLot.id == LotTrim.production_lot_id)
            .where(LotTrim.id == trim_id, ProductionLot.company_id == company_id)
        )
        trim = result.scalar_one_or_none()
        if not trim:
            return None
        for field, val in body.model_dump(exclude_unset=True).items():
            setattr(trim, field, val)
        await self.db.flush()
        return trim

    async def update_lot_fabric_actual(
        self, fabric_id: UUID, body: LotFabricActualUpdate, company_id: UUID,
    ) -> LotFabric | None:
        result = await self.db.execute(
            select(LotFabric)
            .join(ProductionLot, ProductionLot.id == LotFabric.production_lot_id)
            .where(LotFabric.id == fabric_id, ProductionLot.company_id == company_id)
        )
        fabric = result.scalar_one_or_none()
        if not fabric:
            return None
        for field, val in body.model_dump(exclude_unset=True).items():
            setattr(fabric, field, val)
        await self.db.flush()
        return fabric

    async def update_lot_yarn_actual(
        self, yarn_id: UUID, body: LotYarnActualUpdate, company_id: UUID,
    ) -> LotYarn | None:
        result = await self.db.execute(
            select(LotYarn)
            .join(ProductionLot, ProductionLot.id == LotYarn.production_lot_id)
            .where(LotYarn.id == yarn_id, ProductionLot.company_id == company_id)
        )
        yarn = result.scalar_one_or_none()
        if not yarn:
            return None
        for field, val in body.model_dump(exclude_unset=True).items():
            setattr(yarn, field, val)
        await self.db.flush()
        return yarn

    async def update_lot_packing_actual(
        self, packing_id: UUID, body: LotPackingActualUpdate, company_id: UUID,
    ) -> LotPackingMaterial | None:
        result = await self.db.execute(
            select(LotPackingMaterial)
            .join(ProductionLot, ProductionLot.id == LotPackingMaterial.production_lot_id)
            .where(LotPackingMaterial.id == packing_id, ProductionLot.company_id == company_id)
        )
        packing = result.scalar_one_or_none()
        if not packing:
            return None
        for field, val in body.model_dump(exclude_unset=True).items():
            setattr(packing, field, val)
        await self.db.flush()
        return packing

    # ── Material Issues (MIS) ──────────────────────────────────────────────

    # ── Lot materials ──────────────────────────────────────────────────────

    async def _get_company_lot(self, lot_id: UUID, company_id: UUID) -> ProductionLot | None:
        return (await self.db.execute(
            select(ProductionLot).where(ProductionLot.id == lot_id, ProductionLot.company_id == company_id)
        )).scalar_one_or_none()

    async def _issued_by_product(self, lot_id: UUID) -> dict[UUID, Decimal]:
        """Net quantity issued to the lot per product: issued less returned."""
        rows = await self.db.execute(
            select(
                MaterialIssueItem.product_id,
                func.sum(MaterialIssueItem.issued_qty - func.coalesce(MaterialIssueItem.returned_qty, 0)),
            )
            .join(MaterialIssue, MaterialIssue.id == MaterialIssueItem.material_issue_id)
            .where(MaterialIssue.production_lot_id == lot_id, MaterialIssue.status != "cancelled")
            .group_by(MaterialIssueItem.product_id)
        )
        return {product_id: qty for product_id, qty in rows.all()}

    async def list_lot_materials(self, lot_id: UUID, company_id: UUID) -> list[dict] | None:
        if not await self._get_company_lot(lot_id, company_id):
            return None
        materials = (await self.db.execute(
            select(LotMaterial).where(LotMaterial.production_lot_id == lot_id)
            .options(selectinload(LotMaterial.product), selectinload(LotMaterial.unit))
            .order_by(LotMaterial.sort_order, LotMaterial.created_at)
        )).scalars().all()
        issued = await self._issued_by_product(lot_id)
        out = []
        for m in materials:
            issued_qty = issued.get(m.product_id, Decimal("0"))
            out.append({
                "id": m.id, "product_id": m.product_id, "product_name": m.product.name,
                "product_code": m.product.code, "product_type": m.product.product_type,
                "unit_id": m.unit_id, "unit_abbreviation": m.unit.abbreviation if m.unit else None,
                "planned_qty": m.planned_qty, "per_piece_qty": m.per_piece_qty, "issued_qty": issued_qty,
                "balance_qty": m.planned_qty - issued_qty if m.planned_qty is not None else None,
                "notes": m.notes,
            })
        return out

    @staticmethod
    def _per_piece(planned: Decimal | None, lot_pieces: int | None) -> Decimal | None:
        if planned is None or not lot_pieces:
            return None
        return (Decimal(planned) / lot_pieces).quantize(Decimal("0.000001"))

    @staticmethod
    def _planned_from_per_piece(per_piece: Decimal | None, lot_pieces: int | None) -> Decimal | None:
        if per_piece is None or not lot_pieces:
            return None
        return (Decimal(per_piece) * lot_pieces).quantize(Decimal("0.0001"))

    async def add_lot_material(self, lot_id: UUID, body: LotMaterialCreate, company_id: UUID) -> LotMaterial | None:
        lot = await self._get_company_lot(lot_id, company_id)
        if not lot:
            return None
        product = (await self.db.execute(
            select(Product).where(Product.id == body.product_id, Product.company_id == company_id)
        )).scalar_one_or_none()
        if not product:
            raise BusinessRulesError("INVALID_PRODUCT", "Choose a product from this company's catalog.")
        existing = (await self.db.execute(
            select(LotMaterial.id).where(LotMaterial.production_lot_id == lot_id, LotMaterial.product_id == body.product_id)
        )).scalar_one_or_none()
        if existing:
            raise BusinessRulesError("DUPLICATE_MATERIAL", f"{product.name} is already on this lot's list — change its quantity instead.")
        count = (await self.db.execute(
            select(func.count(LotMaterial.id)).where(LotMaterial.production_lot_id == lot_id)
        )).scalar_one()
        planned = body.planned_qty
        if planned is None:
            planned = self._planned_from_per_piece(body.per_piece_qty, lot.planned_qty)
        material = LotMaterial(
            production_lot_id=lot_id, product_id=body.product_id,
            unit_id=body.unit_id or product.unit_id, planned_qty=planned,
            per_piece_qty=body.per_piece_qty if body.per_piece_qty is not None else self._per_piece(planned, lot.planned_qty),
            notes=body.notes, sort_order=count, created_at=datetime.now(timezone.utc),
        )
        self.db.add(material)
        await self.db.flush()
        return material

    async def _get_company_lot_material(self, material_id: UUID, company_id: UUID) -> LotMaterial | None:
        return (await self.db.execute(
            select(LotMaterial)
            .join(ProductionLot, ProductionLot.id == LotMaterial.production_lot_id)
            .where(LotMaterial.id == material_id, ProductionLot.company_id == company_id)
        )).scalar_one_or_none()

    async def update_lot_material(self, material_id: UUID, body: LotMaterialUpdate, company_id: UUID) -> LotMaterial | None:
        material = await self._get_company_lot_material(material_id, company_id)
        if not material:
            return None
        updates = body.model_dump(exclude_unset=True)
        for field, value in updates.items():
            setattr(material, field, value)
        # Per piece and planned move together: whichever was changed sets the other.
        lot_pieces = (await self.db.execute(
            select(ProductionLot.planned_qty).where(ProductionLot.id == material.production_lot_id)
        )).scalar_one()
        if "per_piece_qty" in updates and "planned_qty" not in updates:
            material.planned_qty = self._planned_from_per_piece(material.per_piece_qty, lot_pieces)
        elif "planned_qty" in updates and "per_piece_qty" not in updates:
            material.per_piece_qty = self._per_piece(material.planned_qty, lot_pieces)
        await self.db.flush()
        return material

    async def delete_lot_material(self, material_id: UUID, company_id: UUID) -> bool:
        material = await self._get_company_lot_material(material_id, company_id)
        if not material:
            return False
        issued = (await self._issued_by_product(material.production_lot_id)).get(material.product_id, Decimal("0"))
        if issued > 0:
            raise BusinessRulesError(
                "MATERIAL_ISSUED", "Material has already been issued against this line, so it can't be removed.",
            )
        await self.db.delete(material)
        await self.db.flush()
        return True

    async def _copy_new_style_lines(self, lot: ProductionLot, style: Style, fabrics, yarns, trims, packing) -> bool:
        """Copy onto `lot` the Style requirements it doesn't have yet (added
        to the Style after the lot was created). True when anything was added."""
        style = (await self.db.execute(
            select(Style).where(Style.id == style.id).options(
                selectinload(Style.trims).selectinload(StyleTrim.size_breakdown),
                selectinload(Style.packing_materials),
                selectinload(Style.fabrics).selectinload(StyleFabric.size_breakdown),
                selectinload(Style.yarns),
            )
        )).scalar_one()
        skip = {
            *(f.style_fabric_id for f in fabrics), *(y.style_yarn_id for y in yarns),
            *(t.style_trim_id for t in trims), *(p.style_packing_material_id for p in packing),
        } - {None}
        style_rows = [*style.trims, *style.packing_materials, *style.fabrics]
        if all(row.id in skip for row in style_rows):
            return False
        sizes = {
            size_id: qty for size_id, qty in (await self.db.execute(
                select(ProductionLotSize.size_id, ProductionLotSize.planned_qty)
                .where(ProductionLotSize.production_lot_id == lot.id)
            )).all()
        }
        new_trims = await self._copy_style_materials(
            lot.id, style, sizes, lot.planned_qty or 0, datetime.now(timezone.utc),
            skip=skip, existing_fabrics={f.style_fabric_id: f for f in fabrics if f.style_fabric_id},
        )
        if new_trims:
            # Each new trim goes to the stage of the process it's used in.
            stage_by_seq = dict((await self.db.execute(
                select(StyleProcess.seq, ProductionStage.id)
                .join(StyleProcess, StyleProcess.id == ProductionStage.style_process_id)
                .where(ProductionStage.production_lot_id == lot.id)
            )).all())
            for seq, lot_trims in new_trims.items():
                for lot_trim in lot_trims:
                    lot_trim.stage_id = stage_by_seq.get(seq)
        await self.db.flush()
        return True

    async def fill_lot_materials_from_style(
        self, lot_id: UUID, company_id: UUID, *,
        unmatched: list[str] | None = None, copy_new_style_lines: bool = True,
    ) -> int | None:
        """Add the lot's BOM lines that map to a catalog product and aren't on
        its material list yet, then anything already issued to the lot that
        still isn't (with no planned quantity); returns how many were added.

        A BOM line names its material, so the product is found through the
        material batch chosen on the Style (that batch's product), else by an
        exact product name of the same material type. Fabric made from yarn
        is skipped when it has yarn lines — its yarn is what gets issued.
        Lines that map to no product are left for the user to add by hand;
        their names go into `unmatched` so the caller can say which.

        With `copy_new_style_lines`, requirements added to the Style after
        this lot was created are copied onto the lot first, so the fill
        reflects the Style as it is now (lines already on the lot are kept).
        """
        lot = await self._get_company_lot(lot_id, company_id)
        if not lot:
            return None
        style = (await self.db.execute(select(Style).where(Style.id == lot.style_id))).scalar_one_or_none() if lot.style_id else None

        async def rows(model):
            return (await self.db.execute(select(model).where(model.production_lot_id == lot_id))).scalars().all()

        fabrics, yarns, trims, packing = await rows(LotFabric), await rows(LotYarn), await rows(LotTrim), await rows(LotPackingMaterial)

        if style and copy_new_style_lines and await self._copy_new_style_lines(lot, style, fabrics, yarns, trims, packing):
            fabrics, yarns, trims, packing = await rows(LotFabric), await rows(LotYarn), await rows(LotTrim), await rows(LotPackingMaterial)

        # Style row -> chosen material batch -> that batch's product.
        batch_by_style_row: dict[UUID, UUID] = {}
        if style:
            for model in (StyleFabric, StyleYarn, StyleTrim):
                for row_id, batch_id in (await self.db.execute(
                    select(model.id, model.lot_id).where(model.style_id == style.id, model.lot_id.is_not(None))
                )).all():
                    batch_by_style_row[row_id] = batch_id
        product_by_batch: dict[UUID, UUID] = {}
        if batch_by_style_row:
            product_by_batch = {
                batch_id: product_id for batch_id, product_id in (await self.db.execute(
                    select(InventoryLot.id, InventoryLot.product_id)
                    .where(InventoryLot.id.in_(set(batch_by_style_row.values())), InventoryLot.product_id.is_not(None))
                )).all()
            }

        products = (await self.db.execute(
            select(Product).where(Product.company_id == company_id, Product.product_type.in_(("fabric", "yarn", "trim", "packing")))
        )).scalars().all()
        product_by_id = {p.id: p for p in products}
        product_by_name = {(p.product_type, p.name.strip().lower()): p.id for p in products}
        unit_by_abbr = {
            abbr.strip().lower(): unit_id for unit_id, abbr in (await self.db.execute(
                select(Unit.id, Unit.abbreviation).where(Unit.company_id == company_id)
            )).all()
        }

        def resolve(material_type: str, name: str, style_row_id: UUID | None) -> UUID | None:
            batch = batch_by_style_row.get(style_row_id) if style_row_id else None
            return product_by_batch.get(batch) if batch else product_by_name.get((material_type, name.strip().lower()))

        needed: dict[UUID, list] = {}   # product_id -> [planned_qty, unit text]

        def need(product_id: UUID | None, qty: Decimal | None, unit: str | None, name: str | None = None) -> None:
            if not product_id or product_id not in product_by_id:
                if name and unmatched is not None and name not in unmatched:
                    unmatched.append(name)
                return
            if product_id in needed:
                current = needed[product_id][0]
                needed[product_id][0] = qty if current is None else current + (qty or 0)
            else:
                needed[product_id] = [qty, unit]

        # A garment lot is made from fabric, whether the fabric was bought or
        # made from yarn (that happens in Yarn to Fabric Production).
        for fb in fabrics:
            need(resolve("fabric", fb.fabric_name, fb.style_fabric_id), fb.planned_qty, fb.unit, fb.fabric_name)
        for tr in trims:
            need(resolve("trim", tr.trim_name, tr.style_trim_id), tr.planned_qty, tr.unit, tr.trim_name)
        for pm in packing:
            need(pm.product_id or product_by_name.get(("packing", pm.material_name.strip().lower())), pm.planned_qty, pm.unit, pm.material_name)

        for product_id in await self._issued_by_product(lot_id):
            if product_id not in needed:
                need(product_id, None, None)

        already = set((await self.db.execute(
            select(LotMaterial.product_id).where(LotMaterial.production_lot_id == lot_id)
        )).scalars().all())
        now = datetime.now(timezone.utc)
        added = 0
        for product_id, (qty, unit) in needed.items():
            if product_id in already:
                continue
            unit_id = unit_by_abbr.get((unit or "").strip().lower()) or product_by_id[product_id].unit_id
            self.db.add(LotMaterial(
                production_lot_id=lot_id, product_id=product_id, unit_id=unit_id, planned_qty=qty,
                per_piece_qty=self._per_piece(qty, lot.planned_qty),
                sort_order=len(already) + added, created_at=now,
            ))
            added += 1
        await self.db.flush()
        return added

    async def list_mis(
        self, company_id: UUID, lot_id: UUID | None = None,
        page: int = 1, page_size: int = 50,
    ) -> tuple[list[MaterialIssue], int]:
        q = (
            select(MaterialIssue)
            .where(MaterialIssue.company_id == company_id)
            .options(selectinload(MaterialIssue.production_lot), selectinload(MaterialIssue.items))
        )
        if lot_id:
            q = q.where(MaterialIssue.production_lot_id == lot_id)
        total = (await self.db.execute(select(func.count()).select_from(q.subquery()))).scalar() or 0
        q = q.order_by(MaterialIssue.created_at.desc()).offset((page - 1) * page_size).limit(page_size)
        return (await self.db.execute(q)).scalars().all(), total

    async def get_mis(self, mis_id: UUID, company_id: UUID) -> MaterialIssue | None:
        result = await self.db.execute(
            select(MaterialIssue)
            .where(MaterialIssue.id == mis_id, MaterialIssue.company_id == company_id)
            .options(selectinload(MaterialIssue.production_lot), selectinload(MaterialIssue.items))
        )
        return result.scalar_one_or_none()

    async def _accumulate_material_actual(self, production_lot_id: UUID, batch_lot_id: UUID, quantity: Decimal) -> None:
        """Adds `quantity` to the actual_qty of whichever LotFabric/LotYarn/
        LotTrim row (on this production lot) was planned against the
        specific inventory batch `batch_lot_id` — a no-op when nothing was
        planned against that exact batch (most issues, since planning
        against a specific received lot is the exception, not the rule)."""
        for lot_model, style_model in ((LotFabric, StyleFabric), (LotYarn, StyleYarn), (LotTrim, StyleTrim)):
            style_fk = "style_fabric_id" if style_model is StyleFabric else ("style_yarn_id" if style_model is StyleYarn else "style_trim_id")
            await self.db.execute(
                update(lot_model)
                .where(
                    getattr(lot_model, "production_lot_id") == production_lot_id,
                    getattr(lot_model, style_fk).in_(
                        select(style_model.id).where(style_model.lot_id == batch_lot_id)
                    ),
                )
                .values(actual_qty=func.coalesce(getattr(lot_model, "actual_qty"), 0) + quantity)
            )

    async def create_mis(self, body: MaterialIssueCreate, company_id: UUID, user_id: UUID) -> MaterialIssue:
        # Phase 8 — "do not allow stock to be issued twice through duplicate
        # requests or retries": the client resends the same idempotency_key
        # if a submission is retried (network blip, double-click before the
        # button disables). If an MIS with that key already exists, return
        # it unchanged instead of issuing the same stock a second time.
        if body.idempotency_key:
            # Held before the check, so a retry sent at the same moment waits
            # and then finds the first one (D-341).
            await hold_numbering(self.db, company_id, MaterialIssue.__tablename__)
            existing = await self.db.execute(
                select(MaterialIssue)
                .where(MaterialIssue.company_id == company_id, MaterialIssue.idempotency_key == body.idempotency_key)
                .options(selectinload(MaterialIssue.production_lot), selectinload(MaterialIssue.items))
            )
            found = existing.scalar_one_or_none()
            if found:
                return found

        now = datetime.now(timezone.utc)
        issue_number = await _next_seq(self.db, "MIS", company_id, MaterialIssue)

        mis = MaterialIssue(
            company_id=company_id, issue_number=issue_number,
            production_lot_id=body.production_lot_id, stage_id=body.stage_id,
            warehouse_id=body.warehouse_id, issue_date=body.issue_date,
            idempotency_key=body.idempotency_key,
            notes=body.notes, created_by=user_id, created_at=now,
        )
        self.db.add(mis)
        await self.db.flush()

        for item_data in body.items:
            kind = (await self.db.execute(select(Product.product_type).where(Product.id == item_data.product_id))).scalar_one_or_none()
            if kind == "yarn":
                raise BusinessRulesError(
                    "YARN_NOT_FOR_LOTS",
                    "Yarn isn't issued to garment lots: it's used in Yarn to Fabric Production, and the fabric made is issued here.")
            # FIFO costing (item #10): the client sends only quantity, not a
            # rate — each cost layer consumed becomes its own line so, e.g.,
            # issuing 15 when 10 were bought at ₹100 and 10 more at ₹200
            # produces two lines: 10 @ ₹100 and 5 @ ₹200, not one blended rate.
            # Batches reserved for this lot are used first, then FIFO.
            inv_txns = []
            for alloc, qty in await self._mis_plan(body, item_data):
                params = IssueParams(
                    company_id=company_id,
                    product_id=item_data.product_id,
                    variant_id=item_data.variant_id,
                    warehouse_id=body.warehouse_id,
                    quantity=qty,
                    unit_id=item_data.unit_id,
                    unit_cost=Decimal("0"),
                    material_type="raw_material",
                    transaction_date=body.issue_date,
                    reference_type="material_issue",
                    reference_id=mis.id,
                    notes=f"MIS {issue_number}",
                )
                txns = await self.inv.issue_fifo(
                    params, user_id=user_id,
                    from_lot_id=alloc.inventory_lot_id if alloc else item_data.lot_id,
                    exclude_allocation_id=alloc.id if alloc else None,
                )
                if alloc is not None:
                    alloc.issued_qty = alloc.issued_qty + qty
                    if alloc.issued_qty >= alloc.quantity:
                        alloc.status = "issued"
                inv_txns.extend(txns)
            await self.db.flush()

            for i, inv_txn in enumerate(inv_txns):
                self.db.add(MaterialIssueItem(
                    material_issue_id=mis.id,
                    product_id=item_data.product_id,
                    variant_id=item_data.variant_id,
                    lot_id=inv_txn.lot_id,
                    planned_qty=item_data.planned_qty if i == 0 else None,
                    issued_qty=inv_txn.quantity,
                    unit_id=item_data.unit_id,
                    unit_cost=inv_txn.unit_cost,
                    total_cost=inv_txn.total_cost,
                    inv_transaction_id=inv_txn.id,
                ))
                # Material planning vs actual consumption (Phase 11): when the
                # consumed batch (inv_txn.lot_id) is the same specific batch a
                # StyleFabric/StyleYarn/StyleTrim row was planned against, roll
                # the issued quantity into that material's LOT-level
                # actual_qty automatically — no manual entry needed for the
                # common case of planning against a received batch.
                if inv_txn.lot_id is not None:
                    await self._accumulate_material_actual(body.production_lot_id, inv_txn.lot_id, inv_txn.quantity)

        await self.db.flush()

        result = await self.db.execute(
            select(MaterialIssue).where(MaterialIssue.id == mis.id)
            .options(selectinload(MaterialIssue.production_lot), selectinload(MaterialIssue.items))
        )
        return result.scalar_one()

    async def _mis_plan(self, body: MaterialIssueCreate, item) -> list[tuple["LotMaterialAllocation | None", Decimal]]:
        """How an MIS line is drawn: its named reservation, or this lot's open
        reservations of that material in this warehouse (oldest first), then
        anything left by FIFO."""
        from app.models.inventory import LotMaterialAllocation
        q = select(LotMaterialAllocation).where(
            LotMaterialAllocation.production_lot_id == body.production_lot_id,
            LotMaterialAllocation.product_id == item.product_id,
            LotMaterialAllocation.warehouse_id == body.warehouse_id,
            LotMaterialAllocation.status == "reserved",
        ).order_by(LotMaterialAllocation.created_at).with_for_update()
        if item.allocation_id:
            q = q.where(LotMaterialAllocation.id == item.allocation_id)
        elif item.lot_id:
            q = q.where(LotMaterialAllocation.inventory_lot_id == item.lot_id)
        if item.variant_id:
            q = q.where(LotMaterialAllocation.variant_id == item.variant_id)
        allocations = (await self.db.execute(q)).scalars().all()
        if item.allocation_id and not allocations:
            raise BusinessRulesError("ALLOCATION_CLOSED", "That reservation is already issued or released")
        plan: list = []
        left = item.issued_qty
        for a in allocations:
            if left <= 0:
                break
            take = min(a.quantity - a.issued_qty, left)
            if take > 0:
                plan.append((a, take))
                left -= take
        if left > 0:
            if item.allocation_id:
                raise BusinessRulesError("OVER_RESERVATION", "That's more than is reserved; reserve more or issue the rest separately")
            plan.append((None, left))
        return plan

    async def record_mis_item_return(
        self, item_id: UUID, body: MISItemReturnUpdate, company_id: UUID, user_id: UUID,
    ) -> MaterialIssueItem | None:
        """Records Used/Returned/Wastage against an issued material
        (spec §18/§19). A returned quantity flows back into real inventory
        via InventoryService.receive() - the same unified-inventory
        principle create_mis's issue() call already follows, just the
        inverse movement - which is what makes it "recoverable/resale"
        rather than a bare status flag.
        """
        result = await self.db.execute(
            select(MaterialIssueItem)
            .join(MaterialIssue, MaterialIssue.id == MaterialIssueItem.material_issue_id)
            .where(MaterialIssueItem.id == item_id, MaterialIssue.company_id == company_id)
            .options(selectinload(MaterialIssueItem.material_issue))
        )
        item = result.scalar_one_or_none()
        if not item:
            return None

        # A field left out keeps its value; a field sent empty (null) clears it.
        sent = body.model_fields_set
        used = body.used_qty if "used_qty" in sent else item.used_qty
        returned = body.returned_qty if "returned_qty" in sent else item.returned_qty
        wastage = body.wastage_qty if "wastage_qty" in sent else item.wastage_qty
        total = (used or Decimal("0")) + (returned or Decimal("0")) + (wastage or Decimal("0"))
        if total > item.issued_qty:
            raise QuantityValidationError(
                f"Used + Returned + Wastage ({total}) cannot exceed the issued quantity ({item.issued_qty})"
            )

        previous_returned = item.returned_qty or Decimal("0")
        delta = (returned or Decimal("0")) - previous_returned
        if delta > 0:
            mis = item.material_issue
            inv_txn = await self.inv.receive(
                ReceiveParams(
                    company_id=company_id,
                    product_id=item.product_id,
                    variant_id=item.variant_id,
                    warehouse_id=mis.warehouse_id,
                    lot_id=item.lot_id,   # back into the batch it came from, at its cost
                    quantity=delta,
                    unit_id=item.unit_id,
                    unit_cost=item.unit_cost,
                    material_type="raw_material",
                    transaction_date=datetime.now(timezone.utc).date(),
                    reference_type="mis_return",
                    reference_id=item.id,
                    notes=f"Return against MIS {mis.issue_number}",
                ),
                user_id=user_id,
            )
            await self.db.flush()
            item.return_inv_transaction_id = inv_txn.id
        elif delta < 0:
            # The return was lowered: take the difference back out of the
            # batch it went into, so stock isn't left overstated.
            mis = item.material_issue
            try:
                await self.inv.issue_fifo(
                    IssueParams(
                        company_id=company_id,
                        product_id=item.product_id,
                        variant_id=item.variant_id,
                        warehouse_id=mis.warehouse_id,
                        quantity=-delta,
                        unit_id=item.unit_id,
                        unit_cost=item.unit_cost,
                        material_type="raw_material",
                        transaction_date=datetime.now(timezone.utc).date(),
                        reference_type="mis_return",
                        reference_id=item.id,
                        notes=f"Return lowered on MIS {mis.issue_number}",
                    ),
                    user_id=user_id,
                    from_lot_id=item.lot_id,
                )
            except BusinessRulesError as exc:
                if exc.code != "INSUFFICIENT_STOCK":
                    raise
                raise QuantityValidationError(
                    f"The returned stock has already been used elsewhere, so the return can't be lowered by "
                    f"{(-delta).normalize():f}. {exc.message}."
                ) from exc
            await self.db.flush()

        item.used_qty = used
        item.returned_qty = returned
        item.wastage_qty = wastage
        if body.notes is not None:
            item.return_notes = body.notes
        await self.db.flush()
        return item

    # ── Production Output (FG receive) ─────────────────────────────────────

    async def list_outputs(
        self, company_id: UUID, lot_id: UUID | None = None,
        page: int = 1, page_size: int = 50,
    ) -> tuple[list[ProductionOutput], int]:
        q = (
            select(ProductionOutput)
            .where(ProductionOutput.company_id == company_id)
            .options(selectinload(ProductionOutput.production_lot))
        )
        if lot_id:
            q = q.where(ProductionOutput.production_lot_id == lot_id)
        total = (await self.db.execute(select(func.count()).select_from(q.subquery()))).scalar() or 0
        q = q.order_by(ProductionOutput.created_at.desc()).offset((page - 1) * page_size).limit(page_size)
        return (await self.db.execute(q)).scalars().all(), total

    async def get_output(self, output_id: UUID, company_id: UUID) -> ProductionOutput | None:
        result = await self.db.execute(
            select(ProductionOutput)
            .where(ProductionOutput.id == output_id, ProductionOutput.company_id == company_id)
            .options(selectinload(ProductionOutput.production_lot))
        )
        return result.scalar_one_or_none()

    async def create_output(
        self, body: ProductionOutputCreate, company_id: UUID, user_id: UUID,
    ) -> ProductionOutput:
        outputs = await self.create_outputs(
            ProductionOutputBatchCreate(
                production_lot_id=body.production_lot_id, warehouse_id=body.warehouse_id,
                output_date=body.output_date, product_id=body.product_id, unit_id=body.unit_id,
                unit_cost=body.unit_cost or None,
                lines=[ProductionOutputLine(variant_id=body.variant_id, quantity=body.quantity, rejected_qty=body.rejected_qty)],
            ),
            company_id, user_id, require_variant=False,
        )
        return outputs[0]

    async def create_outputs(
        self, body: ProductionOutputBatchCreate, company_id: UUID, user_id: UUID,
        require_variant: bool = True,
    ) -> list[ProductionOutput]:
        """Receive a lot's finished pieces, one output (and one stock batch)
        per SKU line. Lines with no cost typed in are costed at the lot's
        cost per first-quality piece, counting every output of the lot
        including these, so the first SKUs recorded don't carry the whole
        lot's cost; earlier outputs whose stock is untouched follow the new
        cost per piece."""
        now = datetime.now(timezone.utc)
        lot = (await self.db.execute(
            select(ProductionLot).where(ProductionLot.id == body.production_lot_id, ProductionLot.company_id == company_id)
        )).scalar_one_or_none()
        if lot is None:
            raise BusinessRulesError("lot_not_found", "Production lot not found")
        product = (await self.db.execute(
            select(Product).where(Product.id == body.product_id, Product.company_id == company_id)
        )).scalar_one_or_none()
        if product is None:
            raise BusinessRulesError("product_not_found", "Product not found")

        variants = {
            v.id: v for v in (await self.db.execute(
                select(ProductVariant).where(ProductVariant.product_id == product.id)
            )).scalars().all()
        }
        lines = [l for l in body.lines if l.quantity > 0 or (l.rejected_qty or 0) > 0]
        if not lines:
            raise BusinessRulesError("no_output", "Enter the pieces received for at least one SKU.")
        seen: set[UUID | None] = set()
        for line in lines:
            if line.variant_id is not None and line.variant_id not in variants:
                raise BusinessRulesError("variant_mismatch", f"That SKU doesn't belong to {product.name}.")
            if line.variant_id is None and require_variant and variants:
                raise BusinessRulesError("variant_required", f"Pick the SKU (size / colour) of {product.name} for every line.")
            if line.variant_id in seen:
                sku = variants[line.variant_id].sku if line.variant_id else product.code
                raise BusinessRulesError("duplicate_sku", f"{sku or product.name} is entered twice.")
            seen.add(line.variant_id)

        manual = body.unit_cost is not None and body.unit_cost > 0
        unit_cost = body.unit_cost if manual else Decimal("0")
        created: list[ProductionOutput] = []
        for line in lines:
            # Output row first (flushed for its id) so the stock receipt can
            # point back to it (reference_id = output.id).
            output_number = await _next_seq(self.db, "OUT", company_id, ProductionOutput)
            output = ProductionOutput(
                company_id=company_id, output_number=output_number,
                production_lot_id=lot.id, warehouse_id=body.warehouse_id,
                output_date=body.output_date, product_id=product.id, variant_id=line.variant_id,
                quantity=line.quantity, rejected_qty=line.rejected_qty, unit_id=body.unit_id,
                unit_cost=unit_cost, total_cost=(line.quantity * unit_cost).quantize(Decimal("0.01")),
                cost_is_manual=manual, created_by=user_id, created_at=now,
            )
            self.db.add(output)
            await self.db.flush()
            # Rejected-only lines are recorded but put nothing into stock.
            if line.quantity > 0:
                inv_txn = await self.inv.receive(
                    ReceiveParams(
                        company_id=company_id, product_id=product.id, variant_id=line.variant_id,
                        warehouse_id=body.warehouse_id, quantity=line.quantity, unit_id=body.unit_id,
                        unit_cost=unit_cost, material_type="finished_good",
                        transaction_date=body.output_date, reference_type="production_output",
                        reference_id=output.id, notes=f"OUT {output_number}",
                    ),
                    user_id=user_id,
                )
                output.inv_transaction_id = inv_txn.id
            lot.actual_qty += int(line.quantity)
            created.append(output)
        lot.updated_at = now
        await self.db.flush()

        await self._cost_lot_outputs(lot.id, company_id, fallback_product_id=product.id)

        ids = [o.id for o in created]
        result = await self.db.execute(
            select(ProductionOutput).where(ProductionOutput.id.in_(ids))
            .options(selectinload(ProductionOutput.production_lot))
            .execution_options(populate_existing=True)
        )
        by_id = {o.id: o for o in result.scalars().all()}
        return [by_id[i] for i in ids]

    async def fg_over_receipt_warning(self, lot_id: UUID, company_id: UUID) -> str | None:
        """A warning, never a refusal (H7, 2026-12-22): finished pieces
        received on the lot (good + rejected at receipt) have gone past the
        good pieces of its last stage that recorded any. A lot that records
        no stages has nothing to compare with, so it gets no warning."""
        # Read from the tables, not a lot loaded earlier in this request.
        made = (await self.db.execute(
            select(ProductionStage.stage_name,
                   func.coalesce(ProductionStage.output_qty, 0) + func.coalesce(ProductionStage.received_qty, 0))
            .join(ProductionLot, ProductionLot.id == ProductionStage.production_lot_id)
            .where(ProductionStage.production_lot_id == lot_id, ProductionLot.company_id == company_id,
                   func.coalesce(ProductionStage.output_qty, 0) + func.coalesce(ProductionStage.received_qty, 0) > 0)
            .order_by(ProductionStage.created_at.desc()).limit(1)
        )).first()
        if made is None:
            return None
        received = (await self.db.execute(
            select(func.coalesce(func.sum(ProductionOutput.quantity + func.coalesce(ProductionOutput.rejected_qty, 0)), 0))
            .where(ProductionOutput.production_lot_id == lot_id, ProductionOutput.company_id == company_id)
        )).scalar() or Decimal("0")
        if received <= made[1]:
            return None
        return (f"Received {_qty_text(received)} finished pieces, more than the {made[1]} "
                f"good pieces recorded at {made[0]}. Check the receipt, or record the stage.")

    async def _cost_lot_outputs(self, lot_id: UUID, company_id: UUID, fallback_product_id: UUID | None = None) -> None:
        """Cost every automatically-costed output of the lot at the lot's
        current cost per first-quality piece, and push that onto the product's
        cost price. An output whose stock has already moved (sold, issued,
        transferred) keeps the cost it went out at; one with a typed-in cost
        keeps that."""
        await self.db.flush()
        lot_obj = await self.db.get(ProductionLot, lot_id)
        if lot_obj is not None:
            self.db.expire(lot_obj)   # reload outputs and costs fresh
        full_lot = await self.get_lot(lot_id, company_id)
        if full_lot is None:
            return
        per_piece = compute_lot_cost_summary(
            full_lot, default_wastage_pct=await self.default_wastage_pct(company_id)).cost_per_first_quality_piece
        if per_piece is not None:
            await self._sync_product_pricing(full_lot, cost_price=per_piece)
        elif fallback_product_id is not None:
            # Nothing costed on the lot yet: use the product's cost price, so
            # finished goods still carry a stock value instead of ₹0.
            per_piece = (await self.db.execute(
                select(Product.cost_price).where(Product.id == fallback_product_id)
            )).scalar_one_or_none()
        if not per_piece:
            await self.db.flush()
            return
        unit_cost = Decimal(per_piece).quantize(Decimal("0.01"))

        auto = [o for o in full_lot.outputs if not o.cost_is_manual and o.unit_cost != unit_cost]
        txn_ids = [o.inv_transaction_id for o in auto if o.inv_transaction_id]
        txns = {
            t.id: t for t in (await self.db.execute(
                select(InventoryTransaction).where(InventoryTransaction.id.in_(txn_ids))
            )).scalars().all()
        } if txn_ids else {}
        batch_ids = [t.lot_id for t in txns.values() if t.lot_id]
        # A batch is untouched while its own receipt is the only row on it —
        # or the only other row is its "send early" issue, which follows the
        # lot's cost along with it.
        others = (await self.db.execute(
            select(InventoryTransaction)
            .where(InventoryTransaction.lot_id.in_(batch_ids), InventoryTransaction.id.notin_(txn_ids))
        )).scalars().all() if batch_ids else []
        moved = {t.lot_id for t in others if t.reference_type != "lot_dispatch"}
        sent_out: dict[UUID, list[InventoryTransaction]] = {}
        for t in others:
            if t.reference_type == "lot_dispatch":
                sent_out.setdefault(t.lot_id, []).append(t)
        batches = {
            b.id: b for b in (await self.db.execute(
                select(InventoryLot).where(InventoryLot.id.in_(batch_ids))
            )).scalars().all()
        } if batch_ids else {}

        for o in auto:
            txn = txns.get(o.inv_transaction_id) if o.inv_transaction_id else None
            if txn is not None and txn.lot_id in moved:
                continue
            o.unit_cost = unit_cost
            o.total_cost = (o.quantity * unit_cost).quantize(Decimal("0.01"))
            if txn is not None:
                txn.unit_cost = unit_cost
                txn.total_cost = txn.quantity * unit_cost
                if txn.lot_id in batches:
                    batches[txn.lot_id].unit_cost = unit_cost
                for out_txn in sent_out.get(txn.lot_id, []):
                    out_txn.unit_cost = unit_cost
                    out_txn.total_cost = out_txn.quantity * unit_cost
        await self.db.flush()

    # ── Send early (lot dispatches) ─────────────────────────────────────────

    def _lot_product_id(self, lot: ProductionLot) -> UUID | None:
        return lot.style.product_id if lot.style else None

    async def sku_progress(self, lot: ProductionLot) -> list[LotSkuProgressOut]:
        """Per SKU of the lot: planned pieces (colour x size; a garment's parts
        are cut to the same count, so the largest part), pieces received
        (first quality + rejected, sent-early pieces included), pieces sent
        early, and how many are still short."""
        planned: dict[tuple[UUID | None, UUID], int] = {}
        for pc in lot.part_colours:
            for z in pc.sizes:
                k = (pc.colour_id, z.size_id)
                planned[k] = max(planned.get(k, 0), int(z.planned_qty or 0))
        if not planned:
            for z in lot.sizes:
                planned[(lot.colour_id, z.size_id)] = int(z.planned_qty or 0)
        planned = {k: v for k, v in planned.items() if v > 0}

        # The style's product, plus any product the lot has actually put out.
        product_id = self._lot_product_id(lot)
        product_ids = {pid for pid in [product_id, *(o.product_id for o in lot.outputs)] if pid}
        variants = sorted((await self.db.execute(
            select(ProductVariant).where(ProductVariant.product_id.in_(product_ids))
        )).scalars().all(), key=lambda v: v.product_id != product_id) if product_ids else []
        products = {r[0]: (r[1], r[2]) for r in (await self.db.execute(
            select(Product.id, Product.code, Product.name).where(Product.id.in_(product_ids)))).all()} \
            if product_ids else {}
        product_code = products.get(product_id, (None, None))[0]

        received: dict[UUID | None, Decimal] = {}
        for o in lot.outputs:
            received[o.variant_id] = received.get(o.variant_id, Decimal("0")) + o.quantity + (o.rejected_qty or 0)
        sent: dict[UUID | None, Decimal] = {}
        for d in lot.dispatches:
            for ln in d.lines:
                sent[ln.variant_id] = sent.get(ln.variant_id, Decimal("0")) + ln.quantity

        used = set(received) | set(sent)

        def match(colour_id, size_id):
            exact = [v for v in variants if v.size_id == size_id and v.colour_id == colour_id]
            loose = [v for v in variants if v.size_id == size_id and (colour_id is None or v.colour_id is None)]
            found = exact or loose
            return next((v for v in found if v.id in used), found[0] if found else None)

        rows: dict[UUID | None, dict] = {}
        for (colour_id, size_id), qty in planned.items():
            v = match(colour_id, size_id)
            key = v.id if v else None
            # A lot planned by size only has no colour of its own: show the SKU's.
            row = rows.setdefault(key, {"variant": v, "colour_id": colour_id or (v.colour_id if v else None),
                                        "size_id": size_id, "planned": 0})
            row["planned"] += qty
        for key in set(received) | set(sent):
            if key not in rows:
                v = next((x for x in variants if x.id == key), None)
                rows[key] = {"variant": v, "colour_id": v.colour_id if v else None,
                             "size_id": v.size_id if v else None, "planned": 0}

        colour_ids = {r["colour_id"] for r in rows.values() if r["colour_id"]}
        size_ids = {r["size_id"] for r in rows.values() if r["size_id"]}
        colours = dict((await self.db.execute(select(Colour.id, Colour.name).where(Colour.id.in_(colour_ids)))).all()) \
            if colour_ids else {}
        sizes = {r[0]: (r[1], r[2]) for r in (await self.db.execute(
            select(Size.id, Size.name, Size.sort_order).where(Size.id.in_(size_ids)))).all()} if size_ids else {}

        ordered: list[tuple[str, int, str, LotSkuProgressOut]] = []
        for key, r in rows.items():
            got = received.get(key, Decimal("0"))
            v = r["variant"]
            size_name, size_rank = sizes.get(r["size_id"], (None, 0))
            pid = v.product_id if v else product_id
            row = LotSkuProgressOut(
                product_id=pid, product_name=products.get(pid, (None, None))[1],
                variant_id=key, sku=v.sku if v else product_code,
                colour_name=colours.get(r["colour_id"]), size_name=size_name,
                planned_qty=r["planned"], received_qty=got, sent_qty=sent.get(key, Decimal("0")),
                short_qty=max(Decimal(r["planned"]) - got, Decimal("0")),
            )
            ordered.append((row.colour_name or "", size_rank or 0, row.sku or "", row))
        ordered.sort(key=lambda t: t[:3])
        return [t[3] for t in ordered]

    async def list_lot_dispatches(self, lot_id: UUID, company_id: UUID) -> list[LotDispatch]:
        return (await self.db.execute(
            select(LotDispatch).where(LotDispatch.production_lot_id == lot_id, LotDispatch.company_id == company_id)
            .options(selectinload(LotDispatch.lines), selectinload(LotDispatch.customer))
            .order_by(LotDispatch.created_at)
        )).scalars().all()

    async def _next_dispatch_number(self, company_id: UUID) -> str:
        """LDS00001…: one more than the highest number used (not a count, so a
        gap never repeats a number)."""
        await hold_numbering(self.db, company_id, "lot_dispatches")
        rows = (await self.db.execute(
            select(LotDispatch.dispatch_number).where(LotDispatch.company_id == company_id)
        )).scalars().all()
        top = max((int(n[3:]) for n in rows if n.startswith("LDS") and n[3:].isdigit()), default=0)
        return f"LDS{max(top, len(rows)) + 1:05d}"

    async def create_lot_dispatch(
        self, lot_id: UUID, body: LotDispatchCreate, company_id: UUID, user_id: UUID,
    ) -> LotDispatch:
        """Send some SKUs of an open lot to a customer now ("send early").
        Each line is received as the lot's output (costed like any output)
        and issued straight out of that same batch, so stock is unchanged
        and the pieces keep following the lot's cost per piece. The selling
        price per piece is kept for the lot's ROI."""
        lot = await self.get_lot(lot_id, company_id)
        if lot is None:
            raise LookupError("Production lot not found")
        if lot.status in ("completed", "cancelled"):
            raise BusinessRulesError("LOT_CLOSED", f"Lot {lot.lot_number} is {lot.status}; reopen it to send pieces.")
        customer = (await self.db.execute(
            select(Customer).where(Customer.id == body.customer_id, Customer.company_id == company_id)
        )).scalar_one_or_none()
        if customer is None:
            raise LookupError("Customer not found")
        product_id = body.product_id or self._lot_product_id(lot)
        if product_id is None:
            raise BusinessRulesError(
                "NO_PRODUCT", "This lot's style has no finished product linked, so there is no SKU to send.")
        product = (await self.db.execute(
            select(Product).where(Product.id == product_id, Product.company_id == company_id)
        )).scalar_one_or_none()
        if product is None:
            raise LookupError("Product not found")
        unit_id = body.unit_id or product.unit_id
        if unit_id is None:   # the same fallback as Record Output: pieces
            unit_id = (await self.db.execute(
                select(Unit.id).where(Unit.company_id == company_id, func.lower(Unit.abbreviation).in_(["pcs", "pc", "nos"]))
                .order_by(Unit.abbreviation).limit(1)
            )).scalar()
        if unit_id is None:
            raise BusinessRulesError("NO_UNIT", f"{product.name} has no unit; set one on the product first.")

        now = datetime.now(timezone.utc)
        # Received as output first (validates the SKUs, costs them, books stock in).
        outputs = await self.create_outputs(
            ProductionOutputBatchCreate(
                production_lot_id=lot.id, warehouse_id=body.warehouse_id, output_date=body.dispatch_date,
                product_id=product.id, unit_id=unit_id,
                lines=[ProductionOutputLine(variant_id=ln.variant_id, quantity=ln.quantity) for ln in body.lines],
            ),
            company_id, user_id,
        )
        dispatch = LotDispatch(
            company_id=company_id, production_lot_id=lot.id,
            dispatch_number=await self._next_dispatch_number(company_id),
            dispatch_date=body.dispatch_date, customer_id=customer.id, warehouse_id=body.warehouse_id,
            notes=body.notes, created_at=now, created_by=user_id,
        )
        self.db.add(dispatch)
        await self.db.flush()
        receipts = {
            t.id: t for t in (await self.db.execute(
                select(InventoryTransaction).where(InventoryTransaction.id.in_([o.inv_transaction_id for o in outputs]))
            )).scalars().all()
        }
        for ln, out in zip(body.lines, outputs):
            line = LotDispatchLine(
                company_id=company_id, dispatch_id=dispatch.id, production_output_id=out.id,
                product_id=product.id, variant_id=ln.variant_id, quantity=ln.quantity, selling_price=ln.selling_price,
            )
            self.db.add(line)
            await self.db.flush()
            receipt = receipts[out.inv_transaction_id]
            txs, _ = await self.inv.issue_costed(
                IssueParams(
                    company_id=company_id, product_id=product.id, variant_id=ln.variant_id,
                    warehouse_id=body.warehouse_id, lot_id=receipt.lot_id, quantity=ln.quantity, unit_id=unit_id,
                    unit_cost=out.unit_cost, material_type="finished_good", transaction_date=body.dispatch_date,
                    reference_type="lot_dispatch", reference_id=line.id,
                    notes=f"{dispatch.dispatch_number} to {customer.legal_name}",
                ),
                user_id, exact_variant=ln.variant_id is None,
            )
            line.inv_transaction_id = txs[0].id if txs else None
        self._audit(company_id=company_id, production_lot_id=lot.id, entity_type="lot_dispatch",
                    entity_id=dispatch.id, action="sent_early", field_name=None, old_value=None,
                    new_value=f"{dispatch.dispatch_number}: {_qty_text(sum((ln.quantity for ln in body.lines), Decimal('0')))} pcs to {customer.legal_name}",
                    user_id=user_id)
        await self.db.flush()
        return (await self.list_lot_dispatches_by_ids([dispatch.id], company_id))[0]

    async def list_lot_dispatches_by_ids(self, ids: list[UUID], company_id: UUID) -> list[LotDispatch]:
        return (await self.db.execute(
            select(LotDispatch).where(LotDispatch.id.in_(ids), LotDispatch.company_id == company_id)
            .options(selectinload(LotDispatch.lines), selectinload(LotDispatch.customer))
            .execution_options(populate_existing=True)
        )).scalars().all()

    # ── Mistake Log (16-item request #15) ──────────────────────────────────

    async def list_mistake_logs(self, lot_id: UUID, company_id: UUID) -> list[ProductionMistakeLog]:
        result = await self.db.execute(
            select(ProductionMistakeLog)
            .join(ProductionLot, ProductionMistakeLog.production_lot_id == ProductionLot.id)
            .where(ProductionMistakeLog.production_lot_id == lot_id, ProductionLot.company_id == company_id)
            .options(selectinload(ProductionMistakeLog.stage), selectinload(ProductionMistakeLog.staff))
            .order_by(ProductionMistakeLog.mistake_date.desc(), ProductionMistakeLog.created_at.desc())
        )
        return list(result.scalars().all())

    async def last_lot_mistakes(
        self, style_id: UUID, company_id: UUID,
    ) -> tuple[ProductionLot | None, list[ProductionMistakeLog]]:
        """The most recent lot made from this style and the mistakes logged on
        it, so a new lot of the same style can start with them in view."""
        last_lot = (await self.db.execute(
            select(ProductionLot)
            .where(ProductionLot.style_id == style_id, ProductionLot.company_id == company_id)
            .order_by(ProductionLot.created_at.desc()).limit(1)
        )).scalar_one_or_none()
        if last_lot is None:
            return None, []
        return last_lot, await self.list_mistake_logs(last_lot.id, company_id)

    async def create_mistake_log(
        self, lot_id: UUID, body: MistakeLogCreate, company_id: UUID, user_id: UUID,
    ) -> ProductionMistakeLog | None:
        lot = await self.db.execute(
            select(ProductionLot.id).where(ProductionLot.id == lot_id, ProductionLot.company_id == company_id)
        )
        if not lot.scalar_one_or_none():
            return None
        if body.stage_id and not (await self.db.execute(select(ProductionStage.id).where(
                ProductionStage.id == body.stage_id, ProductionStage.production_lot_id == lot_id))).scalar_one_or_none():
            raise BusinessRulesError("BAD_STAGE", "Choose one of this lot's stages")
        if body.staff_id and not (await self.db.execute(select(InternalWorker.id).where(
                InternalWorker.id == body.staff_id, InternalWorker.company_id == company_id))).scalar_one_or_none():
            raise BusinessRulesError("BAD_STAFF", "Choose a worker from the Workers list")
        log = ProductionMistakeLog(
            company_id=company_id, production_lot_id=lot_id,
            stage_id=body.stage_id, process_name=body.process_name,
            staff_id=body.staff_id, staff_name=body.staff_name,
            mistake_date=body.mistake_date, description=body.description,
            problem_type=body.problem_type, action_taken=body.action_taken,
            created_at=datetime.now(timezone.utc), created_by=user_id,
        )
        self.db.add(log)
        await self.db.flush()
        await self.db.refresh(log, attribute_names=["stage", "staff"])
        return log

    async def delete_mistake_log(self, log_id: UUID, company_id: UUID) -> bool:
        result = await self.db.execute(
            select(ProductionMistakeLog)
            .join(ProductionLot, ProductionMistakeLog.production_lot_id == ProductionLot.id)
            .where(ProductionMistakeLog.id == log_id, ProductionLot.company_id == company_id)
        )
        log = result.scalar_one_or_none()
        if not log:
            return False
        await self.db.delete(log)
        await self.db.flush()
        return True
