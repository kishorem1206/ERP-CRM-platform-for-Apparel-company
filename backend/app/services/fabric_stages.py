"""Yarn to Fabric by stages (FabricProduction.workflow = 'staged').

    Style code -> its fabric requirements -> yarn (from our warehouse, FIFO, or
    bought on a PO and delivered straight to the knitter) -> knitting (texture,
    loop length, GSM; can be done over several days) -> greige -> dyeing per
    colour and dia (extra rolls from our stock on the dyer's request) ->
    compacting per colour (weight lost = wastage) -> fabric GRN into our
    warehouse, colour by colour.

No QC stage: the fabric is checked when it reaches our store, at the GRN.

Cost of a colour/dia line at its GRN, as agreed with the client:
    yarn       = all yarn of the production (warehouse FIFO + PO rate)
                 x this line's kg sent to dyeing / kg sent to dyeing on all lines
    knitting   = all knitting charges, split the same way as the yarn
    dyeing     = this line's own charge (its colour's rate x kg)
    extra rolls= the batch cost of rolls issued from stock for this line
    compacting = this line's own compacting charges
    cost / kg  = total / kg actually received (so compacting loss raises it)
Every charge is rate x kg out (or kg in until the output is known), the same
rule as the older process steps, unless a charge is entered.
"""
from datetime import datetime, timezone
from decimal import ROUND_HALF_UP, Decimal
from types import SimpleNamespace
from uuid import UUID

from sqlalchemy import func, select

from app.domain.business_rules import BusinessRulesError
from app.models.inventory import (
    FabricProduction, FabricProductionCompacting, FabricProductionDyeingLine, FabricProductionExtraRoll,
    FabricProductionFabric, FabricProductionKnitting, FabricProductionPoYarn, FabricProductionReceipt,
    FabricProductionReceiptLine, FabricProductionYarnPlan, InventoryLot,
)
from app.models.master import Colour, Product
from app.models.production import ProcessMaster, Style, StyleFabric, StyleYarn
from app.models.purchase import PurchaseOrder, PurchaseOrderItem, Vendor
from app.schemas.inventory import IssueParams, ReceiveParams
from app.services.fabric_production import P2, Q3, FabricProductionService, stock_unit_id, today_ist
from app.services.sku import ensure_variant

ZERO = Decimal("0")
Q4 = Decimal("0.0001")


def _d(v) -> Decimal | None:
    return None if v in (None, "") else Decimal(str(v))


def charge(rate, out_kg, in_kg, entered=None) -> Decimal | None:
    """An entered charge, else rate x kg out (kg in until the output is known)."""
    if entered is not None:
        return Decimal(str(entered)).quantize(P2, ROUND_HALF_UP)
    if rate is None:
        return None
    basis = out_kg if out_kg is not None else in_kg
    return None if basis is None else (Decimal(str(rate)) * Decimal(str(basis))).quantize(P2, ROUND_HALF_UP)


def kg(v) -> str:
    """A kg amount for messages: 27 kg, 12.5 kg."""
    return f"{Decimal(str(v or 0)).quantize(Q3).normalize():f} kg"


def _check_dates(sent, back, what: str) -> None:
    if sent and back and back < sent:
        raise BusinessRulesError("BAD_DATE", f"{what} can't come back before it was sent ({back:%d/%m/%Y} is before {sent:%d/%m/%Y})")


async def po_yarn_used(db, po_item_ids) -> dict:
    """Kg of each PO yarn line already sent to knitters by productions that weren't cancelled."""
    ids = list(po_item_ids)
    if not ids:
        return {}
    rows = await db.execute(
        select(FabricProductionPoYarn.po_item_id, func.sum(FabricProductionPoYarn.quantity))
        .join(FabricProduction, FabricProduction.id == FabricProductionPoYarn.production_id)
        .where(FabricProductionPoYarn.po_item_id.in_(ids), FabricProduction.status != "cancelled")
        .group_by(FabricProductionPoYarn.po_item_id))
    return dict(rows.all())


def po_yarn_allowed(item) -> Decimal:
    """What a PO yarn line can supply: the ordered kg plus its tolerance."""
    return (Decimal(item.ordered_qty) * (1 + Decimal(item.tolerance_pct or 0) / 100)).quantize(Q3)


def vendor_address(v: Vendor | None) -> str | None:
    if not v:
        return None
    parts = [v.address_line1, v.address_line2, v.city, " ".join(x for x in (v.state, v.pincode) if x)]
    text = ", ".join(p for p in parts if p)
    return text or None


class FabricStageService(FabricProductionService):

    # ── Style code -> fabric requirements ───────────────────────────────────

    async def _style(self, style_id: UUID, company_id: UUID) -> Style:
        style = (await self.db.execute(select(Style).where(Style.id == style_id, Style.company_id == company_id))).scalar_one_or_none()
        if not style:
            raise BusinessRulesError("NOT_FOUND", "Style not found")
        return style

    async def _fabric_product_for(self, sf: StyleFabric, company_id: UUID) -> Product | None:
        """The Fabric master entry a style fabric row points to: its product,
        else the product of its linked batch, else the fabric with that name."""
        pid = sf.product_id
        if not pid and sf.lot_id:
            pid = (await self.db.execute(select(InventoryLot.product_id).where(InventoryLot.id == sf.lot_id))).scalar_one_or_none()
        q = select(Product).where(Product.company_id == company_id, Product.product_type == "fabric", Product.deleted_at.is_(None))
        if pid:
            return (await self.db.execute(q.where(Product.id == pid))).scalar_one_or_none()
        return (await self.db.execute(q.where(func.lower(Product.name) == sf.fabric_name.strip().lower()))).scalars().first()

    async def style_requirements(self, style_id: UUID, company_id: UUID) -> dict:
        style = await self._style(style_id, company_id)
        fabrics = (await self.db.execute(select(StyleFabric).where(StyleFabric.style_id == style.id).order_by(StyleFabric.created_at))).scalars().all()
        yarns = (await self.db.execute(select(StyleYarn).where(StyleYarn.style_id == style.id))).scalars().all()
        colours = dict((await self.db.execute(select(Colour.id, Colour.name).where(Colour.company_id == company_id))).all())
        out = []
        for sf in fabrics:
            product = await self._fabric_product_for(sf, company_id)
            mine = [y for y in yarns if y.style_fabric_id == sf.id] or ([y for y in yarns if y.style_fabric_id is None] if len(fabrics) == 1 else [])
            out.append({
                "style_fabric_id": sf.id, "fabric_name": sf.fabric_name, "product_id": product.id if product else None,
                "product_code": product.code if product else None, "product_name": product.name if product else None,
                "source_type": sf.source_type or style.fabric_source, "colour_name": colours.get(sf.colour_id),
                "gsm": sf.gsm, "knit_dia": sf.knit_dia, "finish_dia": sf.finish_dia, "consumption": sf.consumption,
                "unit": sf.unit, "excess_pct": sf.excess_pct, "dyeing_rate": sf.dyeing_rate,
                "yarns": [{"yarn_name": y.yarn_name, "counts": y.counts, "consumption_pct": y.consumption_pct} for y in mine],
            })
        return {"style_id": style.id, "style_code": style.code, "style_name": style.name,
                "fabric_source": style.fabric_source, "fabrics": out}

    async def create_from_style(self, body, company_id: UUID, user_id: UUID) -> FabricProduction:
        """A production of one or more of a style's fabrics, picked by Style code."""
        style = await self._style(body.style_id, company_id)
        if not body.fabrics:
            raise BusinessRulesError("NO_FABRIC", "Choose at least one of the style's fabrics to make")
        style_fabrics = {sf.id: sf for sf in (await self.db.execute(select(StyleFabric).where(StyleFabric.style_id == style.id))).scalars().all()}
        rows: list[tuple[StyleFabric | None, Product, object]] = []
        for line in body.fabrics:
            sf = style_fabrics.get(line.style_fabric_id) if line.style_fabric_id else None
            if line.style_fabric_id and not sf:
                raise BusinessRulesError("BAD_FABRIC", "That fabric isn't one of this style's fabric requirements")
            product = await self._fabric(line.product_id, company_id) if line.product_id else (await self._fabric_product_for(sf, company_id) if sf else None)
            if not product:
                raise BusinessRulesError("NOT_FABRIC", f"{sf.fabric_name if sf else 'That fabric'} isn't in the Fabric master yet; add it there first")
            rows.append((sf, product, line))

        now = datetime.now(timezone.utc)
        first_sf, first_product, first_line = rows[0]
        total_planned = sum((Decimal(str(r[2].planned_qty)) for r in rows if r[2].planned_qty), ZERO) or None
        prod = FabricProduction(
            company_id=company_id, production_number=await self._next_number(company_id), product_id=first_product.id,
            output_warehouse_id=body.output_warehouse_id, planned_output_qty=total_planned, status="draft",
            gsm=first_sf.gsm if first_sf else first_product.gsm, knit_type=first_product.fabric_type or first_product.construction,
            style_id=style.id, workflow="staged", notes=body.notes, created_at=now, updated_at=now, created_by=user_id,
        )
        self.db.add(prod)
        await self.db.flush()
        await self._add_fabrics(prod, rows, company_id)
        await self.db.refresh(prod)
        return prod

    async def _add_fabrics(self, prod: FabricProduction, rows, company_id: UUID) -> None:
        """Adds the fabric rows and turns each one's yarn blend into planned yarn
        (blend % x kg planned)."""
        yarn_products = {n.strip().lower(): i for i, n in (await self.db.execute(select(Product.id, Product.name).where(
            Product.company_id == company_id, Product.product_type == "yarn"))).all()}
        plan: dict[tuple, list] = {}
        all_style_fabrics = []
        if prod.style_id:
            all_style_fabrics = (await self.db.execute(select(StyleFabric.id).where(StyleFabric.style_id == prod.style_id))).scalars().all()
            yarns = (await self.db.execute(select(StyleYarn).where(StyleYarn.style_id == prod.style_id))).scalars().all()
        else:
            yarns = []
        for seq, (sf, product, line) in enumerate(rows, start=1):
            qty = Decimal(str(line.planned_qty)).quantize(Q3) if line.planned_qty else None
            self.db.add(FabricProductionFabric(
                production_id=prod.id, style_fabric_id=sf.id if sf else None, product_id=product.id, seq=seq, planned_qty=qty,
                gsm=sf.gsm if sf else product.gsm, knit_dia=sf.knit_dia if sf else None, finish_dia=sf.finish_dia if sf else None,
            ))
            if not sf:
                continue
            mine = [y for y in yarns if y.style_fabric_id == sf.id] or ([y for y in yarns if y.style_fabric_id is None] if len(all_style_fabrics) == 1 else [])
            yarn_batch = {}
            ids = [y.lot_id for y in mine if y.lot_id]
            if ids:
                yarn_batch = dict((await self.db.execute(select(InventoryLot.id, InventoryLot.product_id).where(InventoryLot.id.in_(ids)))).all())
            for y in mine:
                pct = y.consumption_pct if y.consumption_pct is not None else (Decimal("100") if len(mine) == 1 else None)
                pid = yarn_batch.get(y.lot_id) or yarn_products.get(y.yarn_name.strip().lower())
                key = (pid, y.yarn_name.strip().lower())
                entry = plan.setdefault(key, [pid, y.yarn_name, pct, ZERO, False])
                if qty and pct is not None:
                    entry[3] += qty * pct / 100
                    entry[4] = True
        for pid, name, pct, planned, has_qty in plan.values():
            self.db.add(FabricProductionYarnPlan(
                production_id=prod.id, product_id=pid, yarn_name=name,
                consumption_pct=pct if len(rows) == 1 else None, planned_qty=planned.quantize(Q3) if has_qty else None,
            ))
        await self.db.flush()

    async def create_staged_for_lot(self, lot, product: Product, qty: Decimal | None, company_id: UUID, user_id: UUID) -> FabricProduction:
        """A garment lot short of fabric: the staged production of that fabric
        for the lot's style."""
        sf = None
        if lot.style_id:
            for row in (await self.db.execute(select(StyleFabric).where(StyleFabric.style_id == lot.style_id))).scalars().all():
                p = await self._fabric_product_for(row, company_id)
                if p and p.id == product.id:
                    sf = row
                    break
        now = datetime.now(timezone.utc)
        prod = FabricProduction(
            company_id=company_id, production_number=await self._next_number(company_id), product_id=product.id,
            planned_output_qty=qty, status="draft", gsm=sf.gsm if sf else product.gsm,
            knit_type=product.fabric_type or product.construction, style_id=lot.style_id, workflow="staged",
            production_lot_id=lot.id, notes=f"For garment lot {lot.lot_number}", created_at=now, updated_at=now, created_by=user_id,
        )
        self.db.add(prod)
        await self.db.flush()
        await self._add_fabrics(prod, [(sf, product, SimpleNamespace(planned_qty=qty))], company_id)
        await self.db.refresh(prod)
        return prod

    async def add_fabric(self, production_id: UUID, body, company_id: UUID) -> FabricProduction:
        prod = await self._staged(production_id, company_id)
        sf = None
        if body.style_fabric_id:
            sf = (await self.db.execute(select(StyleFabric).where(
                StyleFabric.id == body.style_fabric_id, StyleFabric.style_id == prod.style_id))).scalar_one_or_none()
            if not sf:
                raise BusinessRulesError("BAD_FABRIC", "That fabric isn't one of this style's fabric requirements")
        product = await self._fabric(body.product_id, company_id) if body.product_id else (await self._fabric_product_for(sf, company_id) if sf else None)
        if not product:
            raise BusinessRulesError("NOT_FABRIC", "Choose a fabric from the Fabric master")
        seq = max((f.seq for f in prod.fabrics), default=0) + 1
        self.db.add(FabricProductionFabric(
            production_id=prod.id, style_fabric_id=sf.id if sf else None, product_id=product.id, seq=seq,
            planned_qty=_d(body.planned_qty), gsm=sf.gsm if sf else product.gsm,
            knit_dia=sf.knit_dia if sf else None, finish_dia=sf.finish_dia if sf else None,
        ))
        return await self._fresh(prod)

    async def update_fabric(self, fabric_id: UUID, body, company_id: UUID) -> FabricProduction:
        row = await self._child(FabricProductionFabric, fabric_id)
        prod = await self._staged(row.production_id, company_id)
        for k, v in body.model_dump(exclude_unset=True).items():
            setattr(row, k, v)
        return await self._fresh(prod)

    async def delete_fabric(self, fabric_id: UUID, company_id: UUID) -> FabricProduction:
        row = await self._child(FabricProductionFabric, fabric_id)
        prod = await self._staged(row.production_id, company_id)
        if any(k.production_fabric_id == row.id for k in prod.knitting) or any(d.production_fabric_id == row.id for d in prod.dyeing_lines):
            raise BusinessRulesError("IN_USE", "This fabric already has knitting or dyeing entries; remove those first")
        if len(prod.fabrics) == 1:
            raise BusinessRulesError("LAST_FABRIC", "A production needs at least one fabric")
        await self.db.delete(row)
        return await self._fresh(prod)

    # ── Helpers ─────────────────────────────────────────────────────────────

    async def _staged(self, production_id: UUID, company_id: UUID) -> FabricProduction:
        prod = await self.get(production_id, company_id, lock=True)
        self._open(prod)
        if prod.workflow != "staged":
            raise BusinessRulesError("NOT_STAGED", f"{prod.production_number} uses the older process steps")
        return prod

    async def _child(self, model, row_id: UUID):
        row = (await self.db.execute(select(model).where(model.id == row_id))).scalar_one_or_none()
        if not row:
            raise BusinessRulesError("NOT_FOUND", "Entry not found")
        return row

    def _fabric_row(self, prod: FabricProduction, fabric_id: UUID) -> FabricProductionFabric:
        row = next((f for f in prod.fabrics if f.id == fabric_id), None)
        if not row:
            raise BusinessRulesError("BAD_FABRIC", "Choose one of this production's fabrics")
        return row

    def _line(self, prod: FabricProduction, line_id: UUID) -> FabricProductionDyeingLine:
        line = next((d for d in prod.dyeing_lines if d.id == line_id), None)
        if not line:
            raise BusinessRulesError("NOT_FOUND", "Dyeing line not found")
        return line

    def _received_line_ids(self, prod: FabricProduction) -> set[UUID]:
        return {ln.dyeing_line_id for r in prod.receipts for ln in r.lines}

    async def _vendor(self, vendor_id: UUID | None, company_id: UUID) -> UUID | None:
        if not vendor_id:
            return None
        ok = (await self.db.execute(select(Vendor.id).where(Vendor.id == vendor_id, Vendor.company_id == company_id))).scalar_one_or_none()
        if not ok:
            raise BusinessRulesError("BAD_VENDOR", "Choose a vendor from the Vendor master")
        return vendor_id

    async def default_rate(self, company_id: UUID, process: str) -> Decimal | None:
        m = await self._master(company_id, name=process)
        return m.default_planned_rate if m else None

    async def _fresh(self, prod: FabricProduction) -> FabricProduction:
        """Flush and reload the production so its stage lists reflect the change just made."""
        await self.db.flush()
        await self.db.refresh(prod)
        return prod

    def _touch(self, prod: FabricProduction) -> None:
        if prod.status == "draft":
            prod.status = "in_process"
            prod.start_date = prod.start_date or today_ist()
        prod.updated_at = datetime.now(timezone.utc)

    # ── Yarn bought on a PO, delivered to the knitter ───────────────────────

    async def add_po_yarn(self, production_id: UUID, body, company_id: UUID) -> FabricProduction:
        prod = await self._staged(production_id, company_id)
        po = (await self.db.execute(select(PurchaseOrder).where(
            PurchaseOrder.id == body.purchase_order_id, PurchaseOrder.company_id == company_id,
            PurchaseOrder.deleted_at.is_(None)))).scalar_one_or_none()
        if not po:
            raise BusinessRulesError("BAD_PO", "Purchase order not found")
        item = (await self.db.execute(select(PurchaseOrderItem).where(
            PurchaseOrderItem.id == body.po_item_id, PurchaseOrderItem.purchase_order_id == po.id))).scalar_one_or_none()
        if not item:
            raise BusinessRulesError("BAD_PO", "Choose a yarn line of that purchase order")
        yarn = (await self.db.execute(select(Product).where(Product.id == item.product_id))).scalar_one()
        if yarn.product_type != "yarn":
            raise BusinessRulesError("NOT_YARN", "That purchase order line isn't yarn")
        qty = Decimal(str(body.quantity)).quantize(Q3)
        if qty <= 0:
            raise BusinessRulesError("BAD_QTY", "Enter the kg delivered")
        used = (await po_yarn_used(self.db, [item.id])).get(item.id, ZERO)
        left = po_yarn_allowed(item) - used
        if qty > left:
            raise BusinessRulesError(
                "OVER_PO", f"Only {kg(max(left, ZERO))} of {yarn.name} is left on {po.po_number} "
                f"(ordered {kg(item.ordered_qty)}, already sent {kg(used)})")
        # The PO rate after discount, before GST (what the yarn costs us).
        if item.ordered_qty and item.taxable_amount:
            rate = (Decimal(item.taxable_amount) / Decimal(item.ordered_qty)).quantize(Q4, ROUND_HALF_UP)
        else:
            rate = (Decimal(item.unit_price) * (1 - Decimal(item.discount_pct or 0) / 100)).quantize(Q4, ROUND_HALF_UP)
        self.db.add(FabricProductionPoYarn(
            production_id=prod.id, purchase_order_id=po.id, po_item_id=item.id, product_id=yarn.id,
            delivered_to_vendor_id=await self._vendor(body.delivered_to_vendor_id, company_id),
            quantity=qty, unit_cost=rate, total_cost=(qty * rate).quantize(P2, ROUND_HALF_UP),
            delivery_date=body.delivery_date or today_ist(), notes=body.notes, created_at=datetime.now(timezone.utc),
        ))
        self._touch(prod)
        return await self._fresh(prod)

    async def delete_po_yarn(self, row_id: UUID, company_id: UUID) -> FabricProduction:
        row = await self._child(FabricProductionPoYarn, row_id)
        prod = await self._staged(row.production_id, company_id)
        if prod.receipts:
            raise BusinessRulesError("RECEIVED", "Fabric has already been received and costed with this yarn")
        await self.db.delete(row)
        return await self._fresh(prod)

    # ── Knitting ────────────────────────────────────────────────────────────

    async def add_knitting(self, production_id: UUID, body, company_id: UUID) -> FabricProduction:
        prod = await self._staged(production_id, company_id)
        fabric = self._fabric_row(prod, body.production_fabric_id)
        rate = body.rate if body.rate is not None else await self.default_rate(company_id, "Knitting")
        greige = Decimal(str(body.greige_kg)).quantize(Q3)
        if greige <= 0:
            raise BusinessRulesError("BAD_QTY", "Enter the greige fabric received from knitting (kg)")
        self.db.add(FabricProductionKnitting(
            production_id=prod.id, production_fabric_id=fabric.id, vendor_id=await self._vendor(body.vendor_id, company_id),
            entry_date=body.entry_date or today_ist(), texture=body.texture, loop_length=body.loop_length,
            gsm=body.gsm if body.gsm is not None else fabric.gsm, dia=body.dia if body.dia is not None else fabric.knit_dia,
            yarn_kg=_d(body.yarn_kg), greige_kg=greige, rate=rate,
            cost=charge(rate, greige, body.yarn_kg, body.cost), notes=body.notes, created_at=datetime.now(timezone.utc),
        ))
        self._touch(prod)
        return await self._fresh(prod)

    async def update_knitting(self, row_id: UUID, body, company_id: UUID) -> FabricProduction:
        row = await self._child(FabricProductionKnitting, row_id)
        prod = await self._staged(row.production_id, company_id)
        if prod.receipts:
            raise BusinessRulesError("RECEIVED", "Fabric has already been received and costed with this knitting")
        fields = body.model_dump(exclude_unset=True)
        if "vendor_id" in fields:
            fields["vendor_id"] = await self._vendor(fields["vendor_id"], company_id)
        if "production_fabric_id" in fields:
            self._fabric_row(prod, fields["production_fabric_id"])
        entered = fields.pop("cost", None)
        for k, v in fields.items():
            setattr(row, k, v)
        row.cost = charge(row.rate, row.greige_kg, row.yarn_kg, entered)
        return await self._fresh(prod)

    async def delete_knitting(self, row_id: UUID, company_id: UUID) -> FabricProduction:
        row = await self._child(FabricProductionKnitting, row_id)
        prod = await self._staged(row.production_id, company_id)
        if prod.receipts:
            raise BusinessRulesError("RECEIVED", "Fabric has already been received and costed with this knitting")
        await self.db.delete(row)
        return await self._fresh(prod)

    # ── Dyeing (colour x dia) ───────────────────────────────────────────────

    async def _colour(self, colour_id: UUID, company_id: UUID) -> str:
        name = (await self.db.execute(select(Colour.name).where(Colour.id == colour_id, Colour.company_id == company_id))).scalar_one_or_none()
        if not name:
            raise BusinessRulesError("BAD_COLOUR", "Choose a colour from the Colour master")
        return name

    @staticmethod
    def _check_dyeing(prod: FabricProduction, line) -> None:
        """Dyed kg back can't exceed what was sent (with any extra rolls), nor be
        less than what has already gone on to compacting; it can't come back before it went."""
        comps = [c for c in prod.compacting if c.dyeing_line_id == line.id] if line.id else []
        if line.output_kg is not None:
            extra = sum((x.quantity for x in prod.extra_rolls if x.dyeing_line_id == line.id), ZERO) if line.id else ZERO
            limit = Decimal(str(line.input_kg)) + extra
            if Decimal(str(line.output_kg)) > limit:
                raise BusinessRulesError(
                    "BAD_QTY", f"{line.colour}: {kg(line.output_kg)} back is more than the {kg(limit)} sent"
                    f"{' (with extra rolls)' if extra else ''}")
        if comps:
            at_comp = sum((c.sent_kg for c in comps), ZERO)
            if line.output_kg is None or Decimal(str(line.output_kg)) < at_comp:
                raise BusinessRulesError(
                    "IN_USE", f"{kg(at_comp)} of {line.colour} has already gone to compacting; "
                    "the dyed kg back can't be less than that")
        _check_dates(line.sent_date, line.received_date, f"Dyed {line.colour}")

    async def add_dyeing_line(self, production_id: UUID, body, company_id: UUID) -> FabricProduction:
        prod = await self._staged(production_id, company_id)
        fabric = self._fabric_row(prod, body.production_fabric_id)
        sent = Decimal(str(body.input_kg)).quantize(Q3)
        if sent <= 0:
            raise BusinessRulesError("BAD_QTY", "Enter the greige kg sent for this colour")
        rate = body.rate if body.rate is not None else await self.default_rate(company_id, "Dyeing")
        out = _d(body.output_kg)
        colour = await self._colour(body.colour_id, company_id)
        self._check_dyeing(prod, SimpleNamespace(id=None, colour=colour, input_kg=sent, output_kg=out,
                                                 sent_date=body.sent_date or today_ist(), received_date=body.received_date))
        self.db.add(FabricProductionDyeingLine(
            production_id=prod.id, production_fabric_id=fabric.id, colour_id=body.colour_id,
            colour=colour,
            dia=body.dia if body.dia is not None else (fabric.finish_dia or fabric.knit_dia),
            vendor_id=await self._vendor(body.vendor_id, company_id), sent_date=body.sent_date or today_ist(),
            received_date=body.received_date, input_kg=sent, output_kg=out, rate=rate,
            cost=charge(rate, out, sent, body.cost), notes=body.notes, created_at=datetime.now(timezone.utc),
        ))
        self._touch(prod)
        return await self._fresh(prod)

    async def update_dyeing_line(self, line_id: UUID, body, company_id: UUID) -> FabricProduction:
        row = await self._child(FabricProductionDyeingLine, line_id)
        prod = await self._staged(row.production_id, company_id)
        if row.id in self._received_line_ids(prod):
            raise BusinessRulesError("RECEIVED", f"{row.colour} has already been received into stock")
        if prod.receipts and ("input_kg" in body.model_fields_set):
            raise BusinessRulesError("RECEIVED", "Kg sent to dyeing can't change once fabric of this production is received: it splits the yarn cost")
        fields = body.model_dump(exclude_unset=True)
        if "vendor_id" in fields:
            fields["vendor_id"] = await self._vendor(fields["vendor_id"], company_id)
        if fields.get("colour_id"):
            row.colour = await self._colour(fields["colour_id"], company_id)
        if "production_fabric_id" in fields:
            self._fabric_row(prod, fields["production_fabric_id"])
        entered = fields.pop("cost", None)
        if fields.get("output_kg") is not None and not fields.get("received_date", row.received_date):
            fields["received_date"] = today_ist()
        # Check the line as it will be before changing anything.
        self._check_dyeing(prod, SimpleNamespace(**{k: fields.get(k, getattr(row, k)) for k in (
            "id", "colour", "input_kg", "output_kg", "sent_date", "received_date")}))
        for k, v in fields.items():
            setattr(row, k, v)
        row.cost = charge(row.rate, row.output_kg, row.input_kg, entered)
        return await self._fresh(prod)

    async def delete_dyeing_line(self, line_id: UUID, company_id: UUID) -> FabricProduction:
        row = await self._child(FabricProductionDyeingLine, line_id)
        prod = await self._staged(row.production_id, company_id)
        if any(x.dyeing_line_id == row.id for x in prod.extra_rolls):
            raise BusinessRulesError("IN_USE", "Extra rolls were issued for this colour; it can't be removed")
        if any(c.dyeing_line_id == row.id for c in prod.compacting) or prod.receipts:
            raise BusinessRulesError("IN_USE", "This colour has gone on to compacting or receipt; it can't be removed")
        await self.db.delete(row)
        return await self._fresh(prod)

    async def issue_extra_roll(self, line_id: UUID, body, company_id: UUID, user_id: UUID) -> FabricProduction:
        """Rolls from our warehouse given to the dyer for this colour on request;
        they leave stock at their batch cost and are charged to this colour."""
        row = await self._child(FabricProductionDyeingLine, line_id)
        prod = await self._staged(row.production_id, company_id)
        if row.id in self._received_line_ids(prod):
            raise BusinessRulesError("RECEIVED", f"{row.colour} has already been received into stock")
        product = await self._fabric(body.product_id, company_id)
        unit_id = await stock_unit_id(self.db, product, company_id)
        when = body.issue_date or today_ist()
        txs = await self.inv.issue_fifo(IssueParams(
            company_id=company_id, product_id=product.id, variant_id=body.variant_id, warehouse_id=body.warehouse_id,
            quantity=Decimal(str(body.quantity)).quantize(Q3), unit_id=unit_id, unit_cost=ZERO, material_type="fabric",
            transaction_date=when, reference_type="fabric_production", reference_id=prod.id,
            notes=f"{prod.production_number}: extra rolls to dyeing ({row.colour})",
        ), user_id=user_id, from_lot_id=body.inventory_lot_id)
        now = datetime.now(timezone.utc)
        for tx in txs:
            self.db.add(FabricProductionExtraRoll(
                production_id=prod.id, dyeing_line_id=row.id, product_id=product.id, variant_id=tx.variant_id,
                inventory_lot_id=tx.lot_id, warehouse_id=body.warehouse_id, unit_id=unit_id, quantity=tx.quantity,
                unit_cost=tx.unit_cost, total_cost=tx.total_cost, inv_transaction_id=tx.id, issue_date=when, created_at=now,
            ))
        self._touch(prod)
        return await self._fresh(prod)

    # ── Compacting (per colour line, partial) ───────────────────────────────

    async def add_compacting(self, production_id: UUID, body, company_id: UUID) -> FabricProduction:
        prod = await self._staged(production_id, company_id)
        line = self._line(prod, body.dyeing_line_id)
        if line.id in self._received_line_ids(prod):
            raise BusinessRulesError("RECEIVED", f"{line.colour} has already been received into stock")
        sent = Decimal(str(body.sent_kg)).quantize(Q3)
        if sent <= 0:
            raise BusinessRulesError("BAD_QTY", "Enter the kg sent for compacting")
        rate = body.rate if body.rate is not None else await self.default_rate(company_id, "Compacting")
        received = _d(body.received_kg)
        self._check_compacting(prod, line, extra_sent=sent)
        self._check_compacting_row(line, SimpleNamespace(sent_kg=sent, received_kg=received,
                                                         sent_date=body.sent_date or today_ist(), received_date=body.received_date))
        self.db.add(FabricProductionCompacting(
            production_id=prod.id, dyeing_line_id=line.id, vendor_id=await self._vendor(body.vendor_id, company_id),
            sent_date=body.sent_date or today_ist(), received_date=body.received_date or (today_ist() if received is not None else None),
            sent_kg=sent, received_kg=received, rate=rate, cost=charge(rate, received, sent, body.cost),
            notes=body.notes, created_at=datetime.now(timezone.utc),
        ))
        self._touch(prod)
        return await self._fresh(prod)

    async def update_compacting(self, row_id: UUID, body, company_id: UUID) -> FabricProduction:
        row = await self._child(FabricProductionCompacting, row_id)
        prod = await self._staged(row.production_id, company_id)
        if row.dyeing_line_id in self._received_line_ids(prod):
            raise BusinessRulesError("RECEIVED", "This colour has already been received into stock")
        fields = body.model_dump(exclude_unset=True)
        if "vendor_id" in fields:
            fields["vendor_id"] = await self._vendor(fields["vendor_id"], company_id)
        entered = fields.pop("cost", None)
        if fields.get("received_kg") is not None and not fields.get("received_date", row.received_date):
            fields["received_date"] = today_ist()
        # Check the entry as it will be before changing anything.
        new = SimpleNamespace(**{k: fields.get(k, getattr(row, k)) for k in ("sent_kg", "received_kg", "sent_date", "received_date")})
        line = self._line(prod, row.dyeing_line_id)
        self._check_compacting(prod, line, extra_sent=new.sent_kg, skip_id=row.id)
        self._check_compacting_row(line, new)
        for k, v in fields.items():
            setattr(row, k, v)
        row.cost = charge(row.rate, row.received_kg, row.sent_kg, entered)
        return await self._fresh(prod)

    @staticmethod
    def _check_compacting(prod: FabricProduction, line, extra_sent=ZERO, skip_id=None) -> None:
        """Only dyed fabric that is back can go to compacting, and no more than came back."""
        if line.output_kg is None:
            raise BusinessRulesError("NOT_BACK", f"Record the dyed {line.colour} back from the dyer before sending it for compacting")
        sent = sum((c.sent_kg for c in prod.compacting if c.dyeing_line_id == line.id and c.id != skip_id), ZERO) + Decimal(str(extra_sent))
        if sent > line.output_kg:
            already = sent - extra_sent
            raise BusinessRulesError(
                "BAD_QTY", f"Only {kg(max(line.output_kg - already, ZERO))} of {line.colour} is left to send for compacting "
                f"({kg(line.output_kg)} came back from dyeing, {kg(already)} already sent)")

    @staticmethod
    def _check_compacting_row(line, row) -> None:
        if row.received_kg is not None and Decimal(str(row.received_kg)) > Decimal(str(row.sent_kg)):
            raise BusinessRulesError("BAD_QTY", f"{line.colour}: {kg(row.received_kg)} back from compacting is more than the {kg(row.sent_kg)} sent")
        _check_dates(row.sent_date, row.received_date, f"Compacted {line.colour}")

    async def delete_compacting(self, row_id: UUID, company_id: UUID) -> FabricProduction:
        row = await self._child(FabricProductionCompacting, row_id)
        prod = await self._staged(row.production_id, company_id)
        if row.dyeing_line_id in self._received_line_ids(prod):
            raise BusinessRulesError("RECEIVED", "This colour has already been received into stock")
        await self.db.delete(row)
        return await self._fresh(prod)

    # ── Costing ─────────────────────────────────────────────────────────────

    @staticmethod
    def po_yarn_cost(prod: FabricProduction) -> Decimal:
        return sum((y.total_cost for y in prod.po_yarns), ZERO)

    def yarn_pool(self, prod: FabricProduction) -> Decimal:
        return self.yarn_cost(prod) + self.po_yarn_cost(prod)

    @staticmethod
    def knitting_pool(prod: FabricProduction) -> Decimal:
        return sum((k.cost or ZERO for k in prod.knitting), ZERO)

    def line_cost(self, prod: FabricProduction, line: FabricProductionDyeingLine) -> dict:
        """The cost build-up of one colour/dia line (see the module docstring)."""
        sent_all = sum((d.input_kg for d in prod.dyeing_lines), ZERO)
        share = (line.input_kg / sent_all) if sent_all else ZERO
        yarn = (self.yarn_pool(prod) * share).quantize(P2, ROUND_HALF_UP)
        knit = (self.knitting_pool(prod) * share).quantize(P2, ROUND_HALF_UP)
        dye = (line.cost or ZERO).quantize(P2)
        extra = sum((x.total_cost for x in prod.extra_rolls if x.dyeing_line_id == line.id), ZERO).quantize(P2)
        comps = [c for c in prod.compacting if c.dyeing_line_id == line.id]
        comp = sum((c.cost or ZERO for c in comps), ZERO).quantize(P2)
        compacted = sum((c.received_kg for c in comps if c.received_kg is not None), ZERO)
        pending = any(c.received_kg is None for c in comps)
        ready_kg = compacted if comps else line.output_kg
        return {
            "share_pct": (share * 100).quantize(Decimal("0.01")), "yarn_cost": yarn, "knitting_cost": knit,
            "dyeing_cost": dye, "extra_roll_cost": extra, "compacting_cost": comp,
            "total_cost": yarn + knit + dye + extra + comp,
            "compacting_sent_kg": sum((c.sent_kg for c in comps), ZERO), "compacting_received_kg": compacted if comps else None,
            "compacting_wastage_kg": sum((c.sent_kg - c.received_kg for c in comps if c.received_kg is not None), ZERO) if comps else None,
            "compacting_pending": pending, "ready_kg": ready_kg,
        }

    # ── Fabric GRN ──────────────────────────────────────────────────────────

    async def _grn_number(self, company_id: UUID) -> str:
        last = (await self.db.execute(select(func.max(FabricProductionReceipt.grn_number)).where(
            FabricProductionReceipt.company_id == company_id, FabricProductionReceipt.grn_number.like("FGRN%")))).scalar()
        seq = int(last[4:]) + 1 if last and last[4:].isdigit() else 1
        return f"FGRN{seq:05d}"

    async def receive(self, production_id: UUID, body, company_id: UUID, user_id: UUID) -> FabricProduction:
        """Receives finished colour/dia lines into our warehouse: each becomes a
        fabric batch of its SKU (fabric-dia-colour) at its own cost per kg."""
        prod = await self._staged(production_id, company_id)
        warehouse_id = body.warehouse_id or prod.output_warehouse_id
        if not warehouse_id:
            raise BusinessRulesError("NO_WAREHOUSE", "Choose the warehouse the fabric goes into")
        if not body.lines:
            raise BusinessRulesError("NO_LINES", "Choose the colours received")
        if self.yarn_pool(prod) <= 0:
            raise BusinessRulesError("NO_YARN", "Record the yarn (from the warehouse or a PO) before receiving fabric")
        received = self._received_line_ids(prod)
        # Check every line before anything is written.
        checked = []
        for item in body.lines:
            line = self._line(prod, item.dyeing_line_id)
            if line.id in received or any(c[0].id == line.id for c in checked):
                raise BusinessRulesError("RECEIVED", f"{line.colour} {self._dia(line)}has already been received")
            cost = self.line_cost(prod, line)
            if cost["compacting_pending"]:
                raise BusinessRulesError("COMPACTING_OPEN", f"{line.colour} {self._dia(line)}is still at compacting; enter what came back first")
            got = Decimal(str(item.received_kg)).quantize(Q3)
            if got <= 0:
                raise BusinessRulesError("BAD_QTY", f"Enter the kg of {line.colour} received")
            ready = cost["ready_kg"]
            if ready is None:
                raise BusinessRulesError("NOT_BACK", f"{line.colour} {self._dia(line)}hasn't come back from the dyer yet; record the dyed kg back first")
            if got > ready:
                raise BusinessRulesError(
                    "BAD_QTY", f"Only {kg(ready)} of {line.colour} {self._dia(line)}is ready; {kg(got)} entered. "
                    "If more came back, correct the dyed or compacted kg first")
            checked.append((line, cost, got))
        when = body.receipt_date or today_ist()
        now = datetime.now(timezone.utc)
        receipt = FabricProductionReceipt(
            company_id=company_id, production_id=prod.id, grn_number=await self._grn_number(company_id),
            receipt_date=when, warehouse_id=warehouse_id, notes=body.notes, created_at=now, created_by=user_id,
        )
        self.db.add(receipt)
        await self.db.flush()
        fabrics = {f.id: f for f in prod.fabrics}
        blend = await self._staged_blend(prod)
        for line, cost, got in checked:
            fabric = fabrics[line.production_fabric_id]
            product = await self._fabric(fabric.product_id, company_id)
            variant = await ensure_variant(self.db, product, dia=line.dia, colour_id=line.colour_id)
            unit_cost = (cost["total_cost"] / got).quantize(Q4, ROUND_HALF_UP)
            knit_gsm = next((k.gsm for k in reversed(prod.knitting) if k.production_fabric_id == fabric.id and k.gsm), None)
            batch = await self.inv.create_batch(
                company_id=company_id, product_id=product.id, variant_id=variant.id, material_type="fabric",
                unit_cost=unit_cost, source_type="production", source_id=prod.id, received_date=when,
                warehouse_id=warehouse_id, user_id=user_id, manufactured_date=when, location_id=body.location_id,
                gsm=knit_gsm or fabric.gsm, diameter_inches=line.dia, colour=line.colour,
                construction=product.fabric_type or product.construction, blend_composition=blend,
                notes=f"{receipt.grn_number} from {prod.production_number}",
            )
            tx = await self.inv.receive(ReceiveParams(
                company_id=company_id, product_id=product.id, variant_id=variant.id, warehouse_id=warehouse_id,
                lot_id=batch.id, quantity=got, unit_id=await stock_unit_id(self.db, product, company_id), unit_cost=unit_cost,
                material_type="fabric", transaction_date=when, reference_type="fabric_production", reference_id=prod.id,
                notes=f"{receipt.grn_number}: {line.colour} received from {prod.production_number} into batch {batch.lot_number}",
            ), user_id=user_id)
            self.db.add(FabricProductionReceiptLine(
                receipt_id=receipt.id, dyeing_line_id=line.id, product_id=product.id, variant_id=variant.id, received_kg=got,
                yarn_cost=cost["yarn_cost"], knitting_cost=cost["knitting_cost"], dyeing_cost=cost["dyeing_cost"],
                extra_roll_cost=cost["extra_roll_cost"], compacting_cost=cost["compacting_cost"],
                total_cost=cost["total_cost"], unit_cost=unit_cost, inventory_lot_id=batch.id,
                inv_transaction_id=getattr(tx, "id", None),
            ))
        self._touch(prod)
        await self.db.flush()
        await self.db.refresh(receipt, ["lines"])
        await self.db.refresh(prod, ["receipts"])
        self._roll_up(prod)
        return prod

    @staticmethod
    def _dia(line) -> str:
        return f'{line.dia.normalize():f}" dia ' if line.dia is not None else ""

    def _roll_up(self, prod: FabricProduction) -> None:
        """Totals of everything received so far, for lists and reports."""
        lines = [ln for r in prod.receipts for ln in r.lines]
        prod.output_qty = sum((ln.received_kg for ln in lines), ZERO) or None
        prod.yarn_cost = sum((ln.yarn_cost for ln in lines), ZERO)
        prod.process_cost = sum((ln.knitting_cost + ln.dyeing_cost + ln.compacting_cost for ln in lines), ZERO)
        prod.other_cost = sum((ln.extra_roll_cost for ln in lines), ZERO)
        prod.total_cost = sum((ln.total_cost for ln in lines), ZERO) or None
        prod.cost_per_unit = (prod.total_cost / prod.output_qty).quantize(Q4, ROUND_HALF_UP) if prod.total_cost and prod.output_qty else None

    async def _staged_blend(self, prod: FabricProduction) -> str | None:
        by_yarn: dict[UUID, Decimal] = {}
        for i in prod.inputs:
            by_yarn[i.product_id] = by_yarn.get(i.product_id, ZERO) + (i.quantity - i.returned_qty)
        for y in prod.po_yarns:
            by_yarn[y.product_id] = by_yarn.get(y.product_id, ZERO) + y.quantity
        total = sum(by_yarn.values(), ZERO)
        if not total:
            return None
        names = dict((await self.db.execute(select(Product.id, Product.name).where(Product.id.in_(by_yarn)))).all())
        return " / ".join(f"{names.get(pid, 'Yarn')} {(q / total * 100).quantize(Decimal('0.1'))}%" for pid, q in by_yarn.items())

    async def close(self, production_id: UUID, company_id: UUID) -> FabricProduction:
        """Closes a production once every colour sent to dyeing is received."""
        prod = await self._staged(production_id, company_id)
        if not prod.dyeing_lines:
            raise BusinessRulesError("NOTHING_RECEIVED", "Nothing has been dyed and received yet")
        pending = [d for d in prod.dyeing_lines if d.id not in self._received_line_ids(prod)]
        if pending:
            raise BusinessRulesError("PENDING", "Still to receive: " + ", ".join(f"{d.colour} {self._dia(d)}".strip() for d in pending))
        self._roll_up(prod)
        prod.status = "completed"
        prod.completed_date = max((r.receipt_date for r in prod.receipts), default=today_ist())
        prod.updated_at = datetime.now(timezone.utc)
        return await self._fresh(prod)

    async def cancel_staged(self, production_id: UUID, company_id: UUID, user_id: UUID) -> FabricProduction:
        """Cancels a production nothing has been received from: yarn and extra
        rolls still out go back to the batches they came from, at their cost."""
        prod = await self._staged(production_id, company_id)
        if prod.receipts:
            raise BusinessRulesError("RECEIVED", "Fabric has already been received from this production; close it instead")
        for inp in prod.inputs:
            left = inp.quantity - inp.returned_qty
            if left > 0:
                await self._return(prod, inp, left, user_id)
        for x in list(prod.extra_rolls):
            await self.inv.receive(ReceiveParams(
                company_id=prod.company_id, product_id=x.product_id, variant_id=x.variant_id, warehouse_id=x.warehouse_id,
                lot_id=x.inventory_lot_id, quantity=x.quantity, unit_id=x.unit_id, unit_cost=x.unit_cost, material_type="fabric",
                transaction_date=today_ist(), reference_type="fabric_production_return", reference_id=prod.id,
                notes=f"{prod.production_number}: extra rolls returned on cancel",
            ), user_id=user_id)
            await self.db.delete(x)
        prod.status = "cancelled"
        prod.updated_at = datetime.now(timezone.utc)
        return await self._fresh(prod)

    # ── Lookups for the screens ─────────────────────────────────────────────

    async def yarn_po_items(self, company_id: UUID) -> list[dict]:
        rows = (await self.db.execute(
            select(PurchaseOrderItem, PurchaseOrder.po_number, PurchaseOrder.status, PurchaseOrder.order_date,
                   Vendor.name, Product.name, Product.code)
            .join(PurchaseOrder, PurchaseOrder.id == PurchaseOrderItem.purchase_order_id)
            .join(Vendor, Vendor.id == PurchaseOrder.vendor_id)
            .join(Product, Product.id == PurchaseOrderItem.product_id)
            .where(PurchaseOrder.company_id == company_id, PurchaseOrder.deleted_at.is_(None),
                   PurchaseOrder.status.notin_(["draft", "cancelled", "rejected"]), Product.product_type == "yarn")
            .order_by(PurchaseOrder.order_date.desc()).limit(300)
        )).all()
        used = await po_yarn_used(self.db, [it.id for it, *_ in rows])
        return [{
            "po_item_id": it.id, "purchase_order_id": it.purchase_order_id, "po_number": po_no, "po_status": st,
            "order_date": od, "vendor_name": vname, "product_id": it.product_id, "product_name": pname, "product_code": pcode,
            "ordered_qty": it.ordered_qty, "received_qty": it.received_qty, "unit_price": it.unit_price,
            "used_in_fabric_qty": used.get(it.id, ZERO),
            "left_qty": max(po_yarn_allowed(it) - used.get(it.id, ZERO), ZERO),
        } for it, po_no, st, od, vname, pname, pcode in rows]
