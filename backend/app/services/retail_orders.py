"""Retail order flow: Order Form → Packing List → Invoice.

Rules:
- An order is priced exactly like a counter bill (MRP incl. GST, item and
  bill discount within the retail limits, above the maximum only with
  approval). It holds no stock and is not a sale.
- An advance on an order is money held, not a sale. It is moved onto the
  invoice as payments (dated when received) when the order is billed; what
  is left can be refunded.
- A packing list takes stock out of the retail warehouse (oldest first) for
  what's packed — never more than ordered and not yet packed. Cancelling a
  packing list that isn't invoiced puts its stock back at the same cost.
- The invoice is an ordinary retail bill made from one customer's packed,
  un-invoiced packing lists: at the order's prices and discounts, then the
  coupon, points and round off, no second stock-out. Credit register,
  returns, points and reports treat it like any other bill.
"""
from datetime import date, datetime, timezone
from decimal import Decimal
from uuid import UUID

from sqlalchemy import func, or_, select
from sqlalchemy.orm import selectinload

from app.domain.business_rules import BusinessRulesError
from app.models.retail import (
    RetailCustomer, RetailInvoice, RetailOrder, RetailOrderAdvance, RetailOrderItem, RetailPackingItem,
    RetailPackingList,
)
from app.schemas.inventory import IssueParams, ReceiveParams
from app.schemas.retail import (
    RetailInvoiceCreate, RetailInvoiceFromPacking, RetailLineIn, RetailOrderAdvanceIn, RetailOrderCreate,
    RetailPackingCreate,
)
from app.services.retail import RetailService, _q

ZERO = Decimal("0")
OPEN = ("open", "partial")


def advance_available(a: RetailOrderAdvance) -> Decimal:
    if a.status != "active":
        return ZERO
    return a.amount - a.applied_amount - a.refunded_amount


def order_status(order: RetailOrder) -> str:
    """open (nothing packed) / partial / completed (all packed, or closed short)."""
    if order.status == "cancelled":
        return "cancelled"
    if order.closed_short_at:
        return "completed"
    packed = sum((i.packed_qty for i in order.items), ZERO)
    if packed <= 0:
        return "open"
    return "completed" if all(i.packed_qty >= i.quantity for i in order.items) else "partial"


class RetailOrderService(RetailService):

    # ── Orders ─────────────────────────────────────────────────────────────

    def _order_query(self):
        return select(RetailOrder).options(
            selectinload(RetailOrder.items), selectinload(RetailOrder.customer), selectinload(RetailOrder.advances),
        )

    async def get_order(self, order_id: UUID, company_id: UUID, lock: bool = False) -> RetailOrder | None:
        q = self._order_query().where(RetailOrder.id == order_id, RetailOrder.company_id == company_id)
        if lock:
            q = q.with_for_update(of=RetailOrder)
        return (await self.db.execute(q)).scalar_one_or_none()

    async def list_orders(
        self, company_id: UUID, search: str | None = None, status: str | None = None,
        customer_id: UUID | None = None, page: int = 1, page_size: int = 50,
    ) -> tuple[list[RetailOrder], int]:
        q = self._order_query().where(RetailOrder.company_id == company_id)
        if search:
            like = f"%{search.strip()}%"
            q = q.join(RetailCustomer, RetailCustomer.id == RetailOrder.customer_id).where(or_(
                RetailOrder.order_number.ilike(like), RetailCustomer.name.ilike(like), RetailCustomer.mobile.like(like),
            ))
        if status == "pending":
            q = q.where(RetailOrder.status.in_(OPEN))
        elif status:
            q = q.where(RetailOrder.status == status)
        if customer_id:
            q = q.where(RetailOrder.customer_id == customer_id)
        total = (await self.db.execute(select(func.count()).select_from(q.subquery()))).scalar() or 0
        rows = (await self.db.execute(
            q.order_by(RetailOrder.order_date.desc(), RetailOrder.order_number.desc())
            .offset((page - 1) * page_size).limit(page_size)
        )).scalars().all()
        return list(rows), total

    async def save_order(
        self, body: RetailOrderCreate, company_id: UUID, user_id: UUID, can_approve: bool,
        order_id: UUID | None = None,
    ) -> RetailOrder | None:
        """Create an order (with an optional advance), or change one that has
        nothing packed yet."""
        if not order_id and body.client_ref:
            existing = (await self.db.execute(select(RetailOrder.id).where(
                RetailOrder.company_id == company_id, RetailOrder.client_ref == body.client_ref,
            ))).scalar_one_or_none()
            if existing:   # submitted twice
                return await self.get_order(existing, company_id)
        customer = await self.get_customer(body.customer_id, company_id)
        if not customer:
            raise BusinessRulesError("NOT_FOUND", "Customer not found")
        on = body.order_date or date.today()
        if body.due_date and body.due_date < on:
            raise BusinessRulesError("BAD_DATE", "Due date can't be before the order date.")
        lines, totals = await self._price(body.items, body.bill_discount_pct, company_id, user_id, can_approve)
        totals.pop("_benefits")
        for line in lines:
            line.pop("unit_id")
        now = datetime.now(timezone.utc)
        fields = dict(customer_id=customer.id, order_date=on, due_date=body.due_date, ship_to=body.ship_to,
                      transport_name=body.transport_name, destination=body.destination)
        if order_id:
            order = await self.get_order(order_id, company_id, lock=True)
            if not order:
                return None
            if order.status != "open" or any(i.packed_qty > 0 for i in order.items):
                raise BusinessRulesError("LOCKED", "Only an order with nothing packed can be changed.")
            if order.customer_id != customer.id and any(advance_available(a) > 0 for a in order.advances):
                raise BusinessRulesError("LOCKED", "This order has an advance — the customer can't be changed.")
            order.items.clear()
            await self.db.flush()
            for k, v in {**fields, **totals}.items():
                setattr(order, k, v)
            order.notes, order.updated_at = body.notes, now
        else:
            order = RetailOrder(
                company_id=company_id, client_ref=body.client_ref, status="open", notes=body.notes,
                created_by=user_id, created_at=now,
                order_number=await self._next_number(RetailOrder, RetailOrder.order_number, "ROF", company_id),
                **fields, **totals,
            )
            self.db.add(order)
            await self.db.flush()
        oid = order.id
        for line in lines:
            self.db.add(RetailOrderItem(order_id=oid, **line))
        await self.db.flush()
        if not order_id and body.advance_amount:
            await self._add_advance(order, RetailOrderAdvanceIn(
                amount=body.advance_amount, mode=body.advance_mode, reference=body.advance_reference,
                advance_date=on,
            ), company_id, user_id)
        self.db.expire(order)
        return await self.get_order(oid, company_id)

    async def cancel_order(self, order_id: UUID, reason: str, refund_mode: str | None,
                           company_id: UUID, user_id: UUID) -> RetailOrder | None:
        order = await self.get_order(order_id, company_id, lock=True)
        if not order:
            return None
        if order.status == "cancelled":
            raise BusinessRulesError("CANCELLED", "This order is already cancelled.")
        if any(i.packed_qty > 0 for i in order.items):
            raise BusinessRulesError(
                "PACKED", "Goods on this order are packed — cancel its packing lists first, or close it short.")
        held = sum((advance_available(a) for a in order.advances), ZERO)
        if held > 0 and not refund_mode:
            raise BusinessRulesError("REFUND_MODE", f"₹{held:,.2f} advance goes back to the customer — choose how it's refunded.")
        for a in order.advances:
            left = advance_available(a)
            if left > 0:
                a.refunded_amount += left
                a.refund_mode = refund_mode
        order.status = "cancelled"
        order.cancelled_at = datetime.now(timezone.utc)
        order.cancel_reason = reason.strip()
        await self.db.flush()
        self.db.expire(order)
        return await self.get_order(order_id, company_id)

    async def close_short(self, order_id: UUID, reason: str, company_id: UUID) -> RetailOrder | None:
        """Stop waiting for the rest: what's not packed is no longer owed or held."""
        order = await self.get_order(order_id, company_id, lock=True)
        if not order:
            return None
        if order.status not in OPEN:
            raise BusinessRulesError("LOCKED", "Only an open or part-packed order can be closed short.")
        if not any(i.packed_qty > 0 for i in order.items):
            raise BusinessRulesError("NOTHING_PACKED", "Nothing is packed yet — cancel the order instead.")
        order.closed_short_at = datetime.now(timezone.utc)
        order.closed_short_reason = reason.strip()
        order.status = "completed"
        await self.db.flush()
        self.db.expire(order)
        return await self.get_order(order_id, company_id)

    # ── Advances ───────────────────────────────────────────────────────────

    async def _add_advance(self, order: RetailOrder, body: RetailOrderAdvanceIn, company_id: UUID, user_id: UUID):
        adv = RetailOrderAdvance(
            company_id=company_id, order_id=order.id, client_ref=body.client_ref,
            advance_date=body.advance_date or date.today(), amount=_q(body.amount),
            applied_amount=ZERO, refunded_amount=ZERO, mode=body.mode, reference=body.reference,
            status="active", created_by=user_id, created_at=datetime.now(timezone.utc),
            receipt_number=await self._next_number(RetailOrderAdvance, RetailOrderAdvance.receipt_number, "RA", company_id),
        )
        self.db.add(adv)
        await self.db.flush()
        return adv

    async def add_advance(self, order_id: UUID, body: RetailOrderAdvanceIn, company_id: UUID, user_id: UUID):
        order = await self.get_order(order_id, company_id, lock=True)
        if not order:
            return None
        if body.client_ref and any(a.client_ref == body.client_ref for a in order.advances):
            return order   # submitted twice
        if order.status not in OPEN:
            raise BusinessRulesError("LOCKED", "An advance can only be taken on an open or part-packed order.")
        await self._add_advance(order, body, company_id, user_id)
        self.db.expire(order)
        return await self.get_order(order_id, company_id)

    async def _advance(self, advance_id: UUID, company_id: UUID) -> RetailOrderAdvance:
        adv = (await self.db.execute(select(RetailOrderAdvance).where(
            RetailOrderAdvance.id == advance_id, RetailOrderAdvance.company_id == company_id,
        ).with_for_update())).scalar_one_or_none()
        if not adv:
            raise BusinessRulesError("NOT_FOUND", "Advance not found")
        return adv

    async def refund_advance(self, advance_id: UUID, amount: Decimal, mode: str, company_id: UUID) -> RetailOrderAdvance:
        adv = await self._advance(advance_id, company_id)
        left = advance_available(adv)
        amount = _q(amount)
        if amount > left:
            raise BusinessRulesError("OVER_REFUND", f"Only ₹{left:,.2f} of this advance is left to refund.")
        adv.refunded_amount += amount
        adv.refund_mode = mode
        await self.db.flush()
        return adv

    async def cancel_advance(self, advance_id: UUID, reason: str, company_id: UUID) -> RetailOrderAdvance:
        """Undo an advance entered by mistake (none of it used or refunded)."""
        adv = await self._advance(advance_id, company_id)
        if adv.status != "active":
            raise BusinessRulesError("CANCELLED", "This advance is already cancelled.")
        if adv.applied_amount or adv.refunded_amount:
            raise BusinessRulesError("USED", "Part of this advance is already on a bill or refunded — it can't be cancelled.")
        adv.status = "cancelled"
        adv.cancelled_at = datetime.now(timezone.utc)
        adv.cancel_reason = reason.strip()
        await self.db.flush()
        return adv

    # ── Packing lists ──────────────────────────────────────────────────────

    def _packing_query(self):
        return select(RetailPackingList).options(
            selectinload(RetailPackingList.items), selectinload(RetailPackingList.customer),
            selectinload(RetailPackingList.order),
        )

    async def get_packing_list(self, packing_id: UUID, company_id: UUID) -> RetailPackingList | None:
        return (await self.db.execute(self._packing_query().where(
            RetailPackingList.id == packing_id, RetailPackingList.company_id == company_id,
        ))).scalar_one_or_none()

    async def list_packing_lists(
        self, company_id: UUID, search: str | None = None, status: str | None = None,
        customer_id: UUID | None = None, order_id: UUID | None = None, page: int = 1, page_size: int = 50,
    ) -> tuple[list[RetailPackingList], int]:
        q = self._packing_query().where(RetailPackingList.company_id == company_id)
        if search:
            like = f"%{search.strip()}%"
            q = q.join(RetailCustomer, RetailCustomer.id == RetailPackingList.customer_id).join(
                RetailOrder, RetailOrder.id == RetailPackingList.order_id).where(or_(
                RetailPackingList.packing_number.ilike(like), RetailOrder.order_number.ilike(like),
                RetailCustomer.name.ilike(like), RetailCustomer.mobile.like(like),
            ))
        if status:
            q = q.where(RetailPackingList.status == status)
        if customer_id:
            q = q.where(RetailPackingList.customer_id == customer_id)
        if order_id:
            q = q.where(RetailPackingList.order_id == order_id)
        total = (await self.db.execute(select(func.count()).select_from(q.subquery()))).scalar() or 0
        rows = (await self.db.execute(
            q.order_by(RetailPackingList.packing_date.desc(), RetailPackingList.packing_number.desc())
            .offset((page - 1) * page_size).limit(page_size)
        )).scalars().all()
        return list(rows), total

    async def create_packing_list(self, body: RetailPackingCreate, company_id: UUID, user_id: UUID) -> RetailPackingList:
        if body.client_ref:
            existing = (await self.db.execute(select(RetailPackingList.id).where(
                RetailPackingList.company_id == company_id, RetailPackingList.client_ref == body.client_ref,
            ))).scalar_one_or_none()
            if existing:
                return await self.get_packing_list(existing, company_id)
        order = await self.get_order(body.order_id, company_id, lock=True)
        if not order:
            raise BusinessRulesError("NOT_FOUND", "Order not found")
        if order.status not in OPEN:
            raise BusinessRulesError("LOCKED", f"Order {order.order_number} is {order.status} — nothing more can be packed.")
        settings = await self.get_settings(company_id)
        if not settings.warehouse_id:
            raise BusinessRulesError("NO_WAREHOUSE", "Set the retail stock warehouse in Retail Settings first.")
        lines = {i.id: i for i in order.items}
        asked: dict[UUID, Decimal] = {}
        for ln in body.items:
            item = lines.get(ln.order_item_id)
            if not item:
                raise BusinessRulesError("NOT_FOUND", "A packed line isn't on this order.")
            asked[item.id] = asked.get(item.id, ZERO) + ln.quantity
        for item_id, qty in asked.items():
            item = lines[item_id]
            pending = item.quantity - item.packed_qty
            if qty > pending:
                raise BusinessRulesError(
                    "OVER_PACKED", f"{item.description}: only {pending.normalize():f} left to pack on this order.")
        now = datetime.now(timezone.utc)
        on = body.packing_date or date.today()
        if on < order.order_date:
            raise BusinessRulesError("BAD_DATE", "Packing date can't be before the order date.")
        pl = RetailPackingList(
            company_id=company_id, client_ref=body.client_ref, order_id=order.id, customer_id=order.customer_id,
            packing_date=on, warehouse_id=settings.warehouse_id, status="packed", box_count=body.box_count,
            transporter=body.transporter if body.transporter is not None else order.transport_name,
            lr_number=body.lr_number, vehicle_number=body.vehicle_number,
            destination=body.destination if body.destination is not None else order.destination,
            notes=body.notes, created_by=user_id, created_at=now,
            packing_number=await self._next_number(RetailPackingList, RetailPackingList.packing_number, "RPL", company_id),
        )
        self.db.add(pl)
        await self.db.flush()
        for n, ln in enumerate(body.items):
            item = lines[ln.order_item_id]
            unit_id = await self._unit_for(item.product_id, company_id)
            # Oldest stock first (FIFO); an unsized line takes unsized stock only.
            txns, cost = await self.inv.issue_costed(IssueParams(
                company_id=company_id, product_id=item.product_id, variant_id=item.variant_id,
                warehouse_id=settings.warehouse_id, quantity=ln.quantity, unit_id=unit_id,
                unit_cost=ZERO, material_type="finished_good", transaction_date=on,
                reference_type="retail_packing_list", reference_id=pl.id,
                notes=f"Retail packing list {pl.packing_number} ({order.order_number})",
            ), user_id=user_id, exact_variant=True)
            self.db.add(RetailPackingItem(
                packing_list_id=pl.id, order_item_id=item.id, product_id=item.product_id, variant_id=item.variant_id,
                description=item.description, quantity=ln.quantity, boxes=ln.boxes, unit_id=unit_id,
                unit_cost=cost, inv_transaction_id=txns[0].id, sort_order=n,
            ))
            item.packed_qty += ln.quantity
        order.status = order_status(order)
        order.updated_at = now
        await self.db.flush()
        return await self.get_packing_list(pl.id, company_id)

    async def _unit_for(self, product_id: UUID, company_id: UUID) -> UUID:
        from app.models.inventory import InventoryTransaction
        from app.models.master import Product
        unit_id = (await self.db.execute(select(Product.unit_id).where(Product.id == product_id))).scalar()
        if not unit_id:
            unit_id = (await self.db.execute(
                select(InventoryTransaction.unit_id).where(
                    InventoryTransaction.product_id == product_id, InventoryTransaction.company_id == company_id,
                ).order_by(InventoryTransaction.created_at.desc()).limit(1)
            )).scalar_one_or_none()
        if not unit_id:
            raise BusinessRulesError("NO_UNIT", "A product on this order has no unit set in the product master")
        return unit_id

    async def cancel_packing_list(self, packing_id: UUID, reason: str, company_id: UUID, user_id: UUID) -> RetailPackingList | None:
        pl = await self.get_packing_list(packing_id, company_id)
        if not pl:
            return None
        if pl.status == "cancelled":
            raise BusinessRulesError("CANCELLED", "This packing list is already cancelled.")
        if pl.invoice_id:
            raise BusinessRulesError("INVOICED", "This packing list is invoiced — cancel the invoice first.")
        order = await self.get_order(pl.order_id, company_id, lock=True)
        lines = {i.id: i for i in order.items}
        today = date.today()
        for it in pl.items:
            await self.inv.receive(ReceiveParams(
                company_id=company_id, product_id=it.product_id, variant_id=it.variant_id,
                warehouse_id=pl.warehouse_id, quantity=it.quantity, unit_id=it.unit_id,
                unit_cost=it.unit_cost, material_type="finished_good", transaction_date=today,
                reference_type="retail_packing_cancel", reference_id=pl.id,
                notes=f"Cancelled retail packing list {pl.packing_number}",
            ), user_id=user_id)
            lines[it.order_item_id].packed_qty -= it.quantity
        pl.status = "cancelled"
        pl.cancelled_at = datetime.now(timezone.utc)
        pl.cancel_reason = reason.strip()
        if order.status != "cancelled":
            order.status = order_status(order)
        await self.db.flush()
        self.db.expire(pl)
        return await self.get_packing_list(packing_id, company_id)

    # ── Invoice from packing lists ─────────────────────────────────────────

    async def _billable(self, ids: list[UUID], company_id: UUID) -> list[RetailPackingList]:
        rows = (await self.db.execute(
            self._packing_query().where(RetailPackingList.id.in_(ids), RetailPackingList.company_id == company_id)
            .with_for_update(of=RetailPackingList)
        )).scalars().all()
        if len(rows) != len(set(ids)):
            raise BusinessRulesError("NOT_FOUND", "A packing list was not found.")
        for pl in rows:
            if pl.status != "packed" or pl.invoice_id:
                raise BusinessRulesError("NOT_BILLABLE", f"{pl.packing_number} is {pl.status} — only packed lists can be invoiced.")
        if len({pl.customer_id for pl in rows}) > 1:
            raise BusinessRulesError("MIXED_CUSTOMERS", "Packing lists of different customers can't go on one invoice.")
        if len({pl.warehouse_id for pl in rows}) > 1:
            raise BusinessRulesError("MIXED_WAREHOUSES", "These packing lists left different warehouses — invoice them separately.")
        return sorted(rows, key=lambda p: (p.packing_date, p.packing_number))

    async def invoice_from_packing_lists(
        self, body: RetailInvoiceFromPacking, company_id: UUID, user_id: UUID, preview: bool = False,
    ):
        """Bill one customer's packed, un-invoiced packing lists. With
        preview=True, returns (lines, totals) without saving."""
        if body.client_ref and not preview:
            existing = (await self.db.execute(select(RetailInvoice.id).where(
                RetailInvoice.company_id == company_id, RetailInvoice.client_ref == body.client_ref,
            ))).scalar_one_or_none()
            if existing:
                return await self.get_invoice(existing, company_id)
        pls = await self._billable(body.packing_list_ids, company_id)
        orders = {}
        for pl in pls:
            if pl.order_id not in orders:
                orders[pl.order_id] = await self.get_order(pl.order_id, company_id, lock=not preview)
        items, agreed, booked = [], [], []
        for pl in pls:
            order = orders[pl.order_id]
            lines = {i.id: i for i in order.items}
            for it in pl.items:
                oi = lines[it.order_item_id]
                items.append(RetailLineIn(product_id=oi.product_id, variant_id=oi.variant_id, quantity=it.quantity,
                                          item_discount_pct=oi.item_discount_pct, unit_price=oi.unit_price))
                agreed.append((oi.unit_price, order.bill_discount_pct))
                booked.append({"unit_id": it.unit_id, "unit_cost": it.unit_cost,
                               "inv_transaction_id": it.inv_transaction_id, "packing_item_id": it.id})
        bills = {o.bill_discount_pct for o in orders.values()}
        bill_pct = bills.pop() if len(bills) == 1 else ZERO
        approved_by = next((o.discount_approved_by for o in orders.values() if o.discount_approved_by), None)
        customer_id = pls[0].customer_id
        if preview:
            customer = await self.get_customer(customer_id, company_id)
            lines, totals = await self._price(
                items, bill_pct, company_id, user_id, False, customer=customer, coupon_code=body.coupon_code,
                redeem_points=body.redeem_points, on=body.invoice_date or date.today(), round_off=body.round_off,
                agreed=agreed,
            )
            advance = sum((advance_available(a) for o in orders.values() for a in o.advances), ZERO)
            return lines, totals, advance
        advances = [a for o in orders.values() for a in o.advances if advance_available(a) > 0]
        # Locked so two bills can't use the same advance.
        if advances:
            await self.db.execute(select(RetailOrderAdvance.id).where(
                RetailOrderAdvance.id.in_([a.id for a in advances])).with_for_update())
        notes = body.notes or ("Packing lists " + ", ".join(p.packing_number for p in pls)
                               + " · Orders " + ", ".join(o.order_number for o in orders.values()))
        invoice = await self.create_invoice(RetailInvoiceCreate(
            client_ref=body.client_ref, customer_id=customer_id, invoice_date=body.invoice_date,
            payment_mode=body.payment_mode, amount_paid_now=body.amount_paid_now,
            collection_mode=body.collection_mode, bill_discount_pct=bill_pct, items=items, notes=notes,
            coupon_code=body.coupon_code, redeem_points=body.redeem_points, round_off=body.round_off,
        ), company_id, user_id, False, agreed=agreed, booked=booked, advances=advances,
            warehouse_id=pls[0].warehouse_id, approved_by=approved_by)
        for pl in pls:
            pl.invoice_id, pl.status = invoice.id, "invoiced"
        await self.db.flush()
        return invoice
