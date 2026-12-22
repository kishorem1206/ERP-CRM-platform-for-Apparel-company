"""PurchaseService: vendor master, purchase orders, and GRN (goods receipt)."""
import re
from datetime import date, datetime, timezone
from decimal import Decimal
from uuid import UUID

from sqlalchemy import Numeric, cast, delete, func, or_, select, text
from sqlalchemy.exc import IntegrityError
from sqlalchemy.ext.asyncio import AsyncSession
from sqlalchemy.orm import selectinload

from app.utils.search import like_contains
from app.domain.business_rules import BusinessRulesError
from app.models.inventory import InventoryTransaction
from app.models.master import Product, ProductVariant
from app.models.purchase import (
    BUILTIN_VENDOR_TYPES, PurchaseEntry, PurchaseEntryItem, PurchaseOrder, PurchaseOrderItem, Vendor,
    VendorBankDetail, VendorContact, VendorType,
)
from app.schemas.inventory import ReceiveParams
from app.schemas.purchase import (
    GRNItemCreate, POItemCreate, PurchaseEntryCreate, PurchaseEntryUpdate, PurchaseOrderCreate, PurchaseOrderEdit,
    PurchaseOrderUpdate, VendorCreate, VendorUpdate,
)
from app.services.inventory import InventoryService
from app.services.active_refs import require_active, require_known
from app.services.numbering import hold_numbering


def _compute_item_amounts(
    unit_price: Decimal,
    ordered_qty: Decimal,
    discount_pct: Decimal,
    gst_rate: Decimal,
    intrastate: bool,
) -> dict:
    gross = (unit_price * ordered_qty).quantize(Decimal("0.01"))
    discount_amount = (gross * discount_pct / 100).quantize(Decimal("0.01"))
    taxable = (gross - discount_amount).quantize(Decimal("0.01"))
    half_rate = (gst_rate / 2).quantize(Decimal("0.01"))

    if intrastate:
        cgst = (taxable * half_rate / 100).quantize(Decimal("0.01"))
        sgst = cgst
        igst = Decimal("0")
    else:
        cgst = Decimal("0")
        sgst = Decimal("0")
        igst = (taxable * gst_rate / 100).quantize(Decimal("0.01"))

    total = (taxable + cgst + sgst + igst).quantize(Decimal("0.01"))
    return {
        "discount_amount": discount_amount,
        "taxable_amount": taxable,
        "cgst_amount": cgst,
        "sgst_amount": sgst,
        "igst_amount": igst,
        "total_amount": total,
    }



def _line_tax(taxable: Decimal, gst_rate: Decimal, intrastate: bool) -> tuple[Decimal, Decimal, Decimal]:
    """CGST, SGST, IGST on a line's taxable value, rounded as on a PO line."""
    rate = gst_rate or Decimal("0")
    if intrastate:
        half = (taxable * (rate / 2).quantize(Decimal("0.01")) / 100).quantize(Decimal("0.01"))
        return half, half, Decimal("0")
    return Decimal("0"), Decimal("0"), (taxable * rate / 100).quantize(Decimal("0.01"))


def _set_grn_totals(entry: PurchaseEntry, lines: list[tuple[Decimal, Decimal]]) -> None:
    """A GRN's taxable value, GST and total from its lines (taxable, rate):
    like the vendor's bill, the total is taxable + GST."""
    taxable = cgst = sgst = igst = Decimal("0")
    for value, rate in lines:
        c, s_, i = _line_tax(value or Decimal("0"), rate, entry.intrastate)
        taxable += value or Decimal("0")
        cgst += c
        sgst += s_
        igst += i
    entry.taxable_amount = taxable
    entry.cgst_amount = cgst
    entry.sgst_amount = sgst
    entry.igst_amount = igst
    entry.total_amount = taxable + cgst + sgst + igst


# ── Receipt tolerance ────────────────────────────────────────────────────────
# A PO line may be received anywhere within ± tolerance_pct of its ordered
# quantity. Outside that range (short or over) the PO can only be closed once
# an admin approves. Internal only — never printed on the PO / GRN PDFs.

def tolerance_range(item: PurchaseOrderItem) -> tuple[Decimal, Decimal]:
    tol = (item.tolerance_pct or Decimal("0")) / 100
    return item.ordered_qty * (1 - tol), item.ordered_qty * (1 + tol)


def line_tolerance_state(item: PurchaseOrderItem) -> str:
    """"short", "within" or "over" the line's tolerance range."""
    low, high = tolerance_range(item)
    received = item.received_qty or Decimal("0")
    if received > high:
        return "over"
    if received < low:
        return "short"
    return "within"


def _receipt_status(po: PurchaseOrder) -> str:
    """A PO's status from what it has received so far: any line above its
    range waits for an admin to approve closing; every line at least fully
    received (and none over) closes it; otherwise it's part-received."""
    if any(line_tolerance_state(i) == "over" for i in po.items):
        return "close_requested"
    if all((i.received_qty or 0) >= i.ordered_qty for i in po.items):
        return "received"
    if any((i.received_qty or 0) > 0 for i in po.items):
        return "partial"
    return "approved"


async def _next_sequence(db: AsyncSession, prefix: str, company_id: UUID, model_cls, number_field) -> str:
    """Next number after the highest one used, so a deleted record never
    makes a number come round again."""
    await hold_numbering(db, company_id, model_cls.__tablename__)
    count = (await db.execute(
        select(func.count()).where(getattr(model_cls, "company_id") == company_id)
    )).scalar() or 0
    highest = (await db.execute(
        select(func.max(cast(func.substring(number_field, f"^{prefix}([0-9]+)$"), Numeric)))
        .where(getattr(model_cls, "company_id") == company_id)
    )).scalar() or 0
    seq = max(count, int(highest)) + 1
    return f"{prefix}{seq:05d}"


class PurchaseService:
    def __init__(self, db: AsyncSession):
        self.db = db
        self.inv = InventoryService(db)

    # ── Vendors ────────────────────────────────────────────────────────────

    async def list_vendors(
        self,
        company_id: UUID,
        active_only: bool = True,
        vendor_type: str | None = None,
        search: str | None = None,
        page: int = 1,
        page_size: int = 50,
    ) -> tuple[list[Vendor], int]:
        q = (
            select(Vendor)
            .where(Vendor.company_id == company_id, Vendor.deleted_at.is_(None))
            .options(selectinload(Vendor.contacts), selectinload(Vendor.bank_details))
        )
        if active_only:
            q = q.where(Vendor.is_active.is_(True))
        if vendor_type:
            q = q.where(Vendor.vendor_type == vendor_type)
        if search:
            pat = like_contains(search.strip())   # % and _ taken literally
            q = q.where(Vendor.name.ilike(pat, escape="\\") | Vendor.code.ilike(pat, escape="\\"))

        total_result = await self.db.execute(select(func.count()).select_from(q.subquery()))
        total = total_result.scalar() or 0

        q = q.order_by(Vendor.code).offset((page - 1) * page_size).limit(page_size)
        result = await self.db.execute(q)
        return result.scalars().all(), total

    async def get_vendor(self, vendor_id: UUID, company_id: UUID) -> Vendor | None:
        result = await self.db.execute(
            select(Vendor)
            .where(Vendor.id == vendor_id, Vendor.company_id == company_id, Vendor.deleted_at.is_(None))
            .options(selectinload(Vendor.contacts), selectinload(Vendor.bank_details))
        )
        return result.scalar_one_or_none()

    # ── Vendor types ──────────────────────────────────────────────────────

    async def list_vendor_types(self, company_id: UUID) -> list[dict]:
        """Built-in types first, then the company's own, by name."""
        custom = (await self.db.execute(
            select(VendorType).where(VendorType.company_id == company_id).order_by(VendorType.name)
        )).scalars().all()
        return [{"code": c, "name": n, "builtin": True} for c, n in BUILTIN_VENDOR_TYPES.items()] + [
            {"code": t.code, "name": t.name, "builtin": False} for t in custom
        ]

    async def create_vendor_type(self, name: str, company_id: UUID) -> dict:
        name = " ".join(name.split())
        if not name:
            raise BusinessRulesError("NAME_REQUIRED", "Type name is required")
        existing = await self.list_vendor_types(company_id)
        if any(t["name"].lower() == name.lower() for t in existing):
            raise BusinessRulesError("DUPLICATE_NAME", f"A vendor type called “{name}” already exists")
        base = re.sub(r"[^a-z0-9]+", "_", name.lower()).strip("_")[:20] or "type"
        codes = {t["code"] for t in existing}
        code, n = base, 2
        while code in codes:
            suffix = f"_{n}"
            code, n = base[: 20 - len(suffix)] + suffix, n + 1
        self.db.add(VendorType(company_id=company_id, code=code, name=name, created_at=datetime.now(timezone.utc)))
        await self.db.flush()
        return {"code": code, "name": name, "builtin": False}

    async def _check_vendor_type(self, code: str, company_id: UUID) -> None:
        if code in BUILTIN_VENDOR_TYPES:
            return
        found = (await self.db.execute(
            select(VendorType.id).where(VendorType.company_id == company_id, VendorType.code == code)
        )).scalar_one_or_none()
        if not found:
            raise BusinessRulesError("UNKNOWN_VENDOR_TYPE", f"Unknown vendor type “{code}”")

    def _set_contacts_and_banks(self, vendor_id: UUID, contacts, banks) -> None:
        """Add contact / bank rows, skipping blank ones; exactly one of each
        is primary (the first, unless one was marked)."""
        def primary_index(rows) -> int:
            return next((i for i, r in enumerate(rows) if r.is_primary), 0)

        if contacts is not None:
            rows = [c for c in contacts if c.name.strip()]
            first = primary_index(rows)
            for i, c in enumerate(rows):
                data = {k: (v.strip() or None) if isinstance(v, str) else v for k, v in c.model_dump().items()}
                data["name"] = c.name.strip()
                data["is_primary"] = i == first
                self.db.add(VendorContact(vendor_id=vendor_id, **data))
        if banks is not None:
            rows = [b for b in banks if (b.bank_name or "").strip() or (b.account_number or "").strip()]
            first = primary_index(rows)
            for i, b in enumerate(rows):
                data = {k: (v.strip() or None) if isinstance(v, str) else v for k, v in b.model_dump().items()}
                if data.get("ifsc"):
                    data["ifsc"] = data["ifsc"].upper()
                data["is_primary"] = i == first
                self.db.add(VendorBankDetail(vendor_id=vendor_id, **data))

    @staticmethod
    def _contact_name(contacts) -> str:
        """A vendor needs at least one contact with a name and phone number;
        returns the primary one's name (the vendor's name when none is given)."""
        rows = [c for c in contacts or [] if c.name.strip() and (c.phone or "").strip()]
        if not rows:
            raise BusinessRulesError("CONTACT_REQUIRED", "Add at least one contact with a name and phone number")
        return next((c for c in rows if c.is_primary), rows[0]).name.strip()

    async def create_vendor(self, body: VendorCreate, company_id: UUID, user_id: UUID) -> Vendor:
        await self._check_vendor_type(body.vendor_type, company_id)
        contact_name = self._contact_name(body.contacts)
        now = datetime.now(timezone.utc)
        vendor = Vendor(
            company_id=company_id,
            code=body.code,
            name=(body.name or "").strip() or contact_name,
            gstin=body.gstin,
            pan=body.pan,
            vendor_type=body.vendor_type,
            payment_terms=body.payment_terms,
            payable_opening_balance=body.payable_opening_balance,
            supplies_product_types=body.supplies_product_types or None,
            address_line1=body.address_line1, address_line2=body.address_line2, city=body.city,
            state=body.state, pincode=body.pincode,
            created_by=user_id,
            created_at=now,
            updated_at=now,
        )
        self.db.add(vendor)
        await self.db.flush()

        self._set_contacts_and_banks(vendor.id, body.contacts, body.bank_details)
        await self.db.flush()

        result = await self.db.execute(
            select(Vendor)
            .where(Vendor.id == vendor.id)
            .options(selectinload(Vendor.contacts), selectinload(Vendor.bank_details))
        )
        return result.scalar_one()

    async def update_vendor(self, vendor_id: UUID, body: VendorUpdate, company_id: UUID) -> Vendor | None:
        vendor = await self.get_vendor(vendor_id, company_id)
        if not vendor:
            return None
        updates = body.model_dump(exclude_unset=True, exclude={"contacts", "bank_details"})
        contact_name = self._contact_name(body.contacts) if "contacts" in body.model_fields_set and body.contacts is not None else None
        if "name" in updates:
            name = (updates["name"] or "").strip()
            if not name:
                name = contact_name or next((c.name for c in vendor.contacts if c.is_primary), None) \
                    or (vendor.contacts[0].name if vendor.contacts else None)
            if not name:
                raise BusinessRulesError("CONTACT_REQUIRED", "Add at least one contact with a name and phone number")
            updates["name"] = name
        if updates.get("vendor_type"):
            await self._check_vendor_type(updates["vendor_type"], company_id)
        if updates.get("payable_opening_balance") is None:
            updates.pop("payable_opening_balance", None)
        else:
            from app.services.money import vendor_opening_used
            paid = (await vendor_opening_used(self.db, [vendor.id])).get(vendor.id, Decimal("0"))
            if updates["payable_opening_balance"] < paid:
                raise BusinessRulesError(
                    "OPENING_BELOW_PAID",
                    f"₹{paid:,.2f} of {vendor.name}'s opening balance is already paid, so it can't be less than that.")
        for field, value in updates.items():
            setattr(vendor, field, value)
        fields = body.model_fields_set
        if "contacts" in fields and body.contacts is not None:
            await self.db.execute(delete(VendorContact).where(VendorContact.vendor_id == vendor.id))
        if "bank_details" in fields and body.bank_details is not None:
            await self.db.execute(delete(VendorBankDetail).where(VendorBankDetail.vendor_id == vendor.id))
        self._set_contacts_and_banks(
            vendor.id,
            body.contacts if "contacts" in fields else None,
            body.bank_details if "bank_details" in fields else None,
        )
        vendor.updated_at = datetime.now(timezone.utc)
        await self.db.flush()
        self.db.expire(vendor)
        return await self.get_vendor(vendor_id, company_id)

    # ── Purchase Orders ────────────────────────────────────────────────────

    async def list_purchase_orders(
        self,
        company_id: UUID,
        status: str | None = None,
        vendor_id: UUID | None = None,
        page: int = 1,
        page_size: int = 50,
        search: str | None = None,
    ) -> tuple[list[PurchaseOrder], int]:
        q = (
            select(PurchaseOrder)
            .where(PurchaseOrder.company_id == company_id, PurchaseOrder.deleted_at.is_(None))
            .options(selectinload(PurchaseOrder.vendor), selectinload(PurchaseOrder.items))
        )
        if status:
            q = q.where(PurchaseOrder.status == status)
        if vendor_id:
            q = q.where(PurchaseOrder.vendor_id == vendor_id)
        if search and search.strip():
            pat = like_contains(search.strip())
            q = q.where(PurchaseOrder.po_number.ilike(pat, escape="\\") | PurchaseOrder.vendor_id.in_(
                select(Vendor.id).where(Vendor.company_id == company_id, Vendor.name.ilike(pat, escape="\\"))))

        total_result = await self.db.execute(select(func.count()).select_from(q.subquery()))
        total = total_result.scalar() or 0

        q = q.order_by(PurchaseOrder.created_at.desc()).offset((page - 1) * page_size).limit(page_size)
        result = await self.db.execute(q)
        return result.scalars().all(), total

    async def get_purchase_order(self, po_id: UUID, company_id: UUID) -> PurchaseOrder | None:
        result = await self.db.execute(
            select(PurchaseOrder)
            .where(PurchaseOrder.id == po_id, PurchaseOrder.company_id == company_id, PurchaseOrder.deleted_at.is_(None))
            .options(selectinload(PurchaseOrder.vendor), selectinload(PurchaseOrder.items))
        )
        return result.scalar_one_or_none()

    async def _check_variants(self, items) -> None:
        """A line's SKU (variant) must be one of its own product's."""
        wanted = {(i.variant_id, i.product_id) for i in items if i.variant_id}
        if not wanted:
            return
        owners = dict((await self.db.execute(
            select(ProductVariant.id, ProductVariant.product_id).where(ProductVariant.id.in_({v for v, _ in wanted}))
        )).all())
        for variant_id, product_id in wanted:
            if owners.get(variant_id) != product_id:
                raise BusinessRulesError("VARIANT_MISMATCH", "That SKU does not belong to the chosen product.")

    async def _take_sku_from_po_lines(self, items, company_id: UUID) -> None:
        """Goods received against a PO line are that line's SKU: its product
        and colour / size / dia variant, so stock lands under the right SKU
        even when the form only sent the product."""
        po_item_ids = {i.po_item_id for i in items if i.po_item_id}
        if not po_item_ids:
            return
        lines = {r.id: r for r in (await self.db.execute(
            select(PurchaseOrderItem.id, PurchaseOrderItem.product_id, PurchaseOrderItem.variant_id)
            .join(PurchaseOrder, PurchaseOrder.id == PurchaseOrderItem.purchase_order_id)
            .where(PurchaseOrderItem.id.in_(po_item_ids), PurchaseOrder.company_id == company_id)
        )).all()}
        for i in items:
            line = lines.get(i.po_item_id) if i.po_item_id else None
            if line is None:
                continue
            if i.product_id != line.product_id or (i.variant_id and line.variant_id and i.variant_id != line.variant_id):
                raise BusinessRulesError("PO_LINE_MISMATCH", "A received line must be the same SKU as its PO line.")
            if i.variant_id is None:
                i.variant_id = line.variant_id

    async def create_purchase_order(
        self,
        body: PurchaseOrderCreate,
        company_id: UUID,
        user_id: UUID,
    ) -> PurchaseOrder:
        await require_active(self.db, company_id, vendor_id=body.vendor_id, warehouse_ids=[body.warehouse_id],
                             product_ids=[i.product_id for i in body.items],
                             variant_ids=[i.variant_id for i in body.items])
        po_number = await _next_sequence(self.db, "PO", company_id, PurchaseOrder, PurchaseOrder.po_number)
        now = datetime.now(timezone.utc)

        po = PurchaseOrder(
            company_id=company_id,
            po_number=po_number,
            vendor_id=body.vendor_id,
            warehouse_id=body.warehouse_id,
            order_date=body.order_date,
            expected_date=body.expected_date,
            notes=body.notes,
            terms=body.terms,
            created_by=user_id,
            created_at=now,
            updated_at=now,
        )
        self.db.add(po)
        await self.db.flush()

        total_taxable = Decimal("0")
        total_cgst = Decimal("0")
        total_sgst = Decimal("0")
        total_igst = Decimal("0")
        total_amount = Decimal("0")

        await self._check_variants(body.items)
        for item_data in body.items:
            amounts = _compute_item_amounts(
                item_data.unit_price,
                item_data.ordered_qty,
                item_data.discount_pct,
                item_data.gst_rate,
                body.intrastate,
            )
            item = PurchaseOrderItem(
                purchase_order_id=po.id,
                product_id=item_data.product_id,
                variant_id=item_data.variant_id,
                unit_id=item_data.unit_id,
                ordered_qty=item_data.ordered_qty,
                unit_price=item_data.unit_price,
                discount_pct=item_data.discount_pct,
                gst_rate=item_data.gst_rate,
                tolerance_pct=item_data.tolerance_pct,
                notes=item_data.notes,
                **amounts,
            )
            self.db.add(item)
            total_taxable += amounts["taxable_amount"]
            total_cgst += amounts["cgst_amount"]
            total_sgst += amounts["sgst_amount"]
            total_igst += amounts["igst_amount"]
            total_amount += amounts["total_amount"]

        po.taxable_amount = total_taxable
        po.cgst_amount = total_cgst
        po.sgst_amount = total_sgst
        po.igst_amount = total_igst
        po.total_amount = total_amount

        await self.db.flush()

        result = await self.db.execute(
            select(PurchaseOrder)
            .where(PurchaseOrder.id == po.id)
            .options(selectinload(PurchaseOrder.vendor), selectinload(PurchaseOrder.items))
        )
        return result.scalar_one()

    async def update_purchase_order(
        self, po_id: UUID, body: PurchaseOrderUpdate, company_id: UUID
    ) -> PurchaseOrder | None:
        po = await self.get_purchase_order(po_id, company_id)
        if not po or po.status != "draft":
            return None
        if body.warehouse_id and body.warehouse_id != po.warehouse_id:
            await require_active(self.db, company_id, warehouse_ids=[body.warehouse_id])
        for field, value in body.model_dump(exclude_unset=True).items():
            setattr(po, field, value)
        po.updated_at = datetime.now(timezone.utc)
        await self.db.flush()
        return po

    async def approve_purchase_order(self, po_id: UUID, company_id: UUID, user_id: UUID) -> PurchaseOrder | None:
        po = await self.get_purchase_order(po_id, company_id)
        if not po or po.status != "draft":
            return None
        po.status = "approved"
        po.approved_by = user_id
        po.approved_at = datetime.now(timezone.utc)
        po.updated_at = datetime.now(timezone.utc)
        await self.db.flush()
        return po

    async def cancel_purchase_order(self, po_id: UUID, company_id: UUID) -> PurchaseOrder | None:
        po = await self.get_purchase_order(po_id, company_id)
        if not po or po.status not in ("draft", "approved"):
            return None
        po.status = "cancelled"
        po.updated_at = datetime.now(timezone.utc)
        await self.db.flush()
        return po

    def _apply_receipt_status(self, po: PurchaseOrder, user_id: UUID | None, now: datetime) -> None:
        """Set the PO's status from its receipts. Going above a line's
        tolerance raises a close request for an admin; coming back inside
        (e.g. a corrected GRN) withdraws it."""
        status = _receipt_status(po)
        if status == "close_requested" and po.status != "close_requested":
            po.close_reason = "Received above the tolerance limit"
            po.close_requested_by = user_id
            po.close_requested_at = now
        elif status != "close_requested" and po.status == "close_requested":
            po.close_reason = po.close_requested_by = po.close_requested_at = None
        po.status = status
        po.updated_at = now

    async def close_purchase_order(
        self, po_id: UUID, company_id: UUID, user_id: UUID, reason: str | None, can_approve: bool,
    ) -> PurchaseOrder | None:
        """Close an approved / part-received PO. Every line within its
        tolerance range closes it straight away; otherwise it needs an admin
        — a user who may approve closes it, anyone else raises a request."""
        po = await self.get_purchase_order(po_id, company_id)
        if not po:
            return None
        if po.status not in ("approved", "partial"):
            raise BusinessRulesError("PO_NOT_OPEN", "Only an approved or part-received PO can be closed.")
        now = datetime.now(timezone.utc)
        within = all(line_tolerance_state(i) == "within" for i in po.items)
        if within or can_approve:
            po.status = "closed"
            po.closed_by = user_id
            po.closed_at = now
            po.close_reason = (reason or "").strip() or None
        else:
            if not (reason or "").strip():
                raise BusinessRulesError(
                    "REASON_REQUIRED", "Some lines are outside their tolerance — give a reason for the admin.",
                )
            po.status = "close_requested"
            po.close_reason = reason.strip()
            po.close_requested_by = user_id
            po.close_requested_at = now
        po.updated_at = now
        await self.db.flush()
        return po

    async def decide_po_close(
        self, po_id: UUID, company_id: UUID, user_id: UUID, approve: bool, reason: str | None = None,
    ) -> PurchaseOrder | None:
        """Admin decision on a close request: approve closes the PO; reject
        reopens it for more receipts (a corrected GRN can also clear it)."""
        po = await self.get_purchase_order(po_id, company_id)
        if not po:
            return None
        if po.status != "close_requested":
            raise BusinessRulesError("NO_CLOSE_REQUEST", "This PO isn't waiting for close approval.")
        now = datetime.now(timezone.utc)
        if approve:
            po.status = "closed"
            po.closed_by = user_id
            po.closed_at = now
        else:
            po.status = "partial" if any((i.received_qty or 0) > 0 for i in po.items) else "approved"
            note = (reason or "").strip()
            po.close_reason = f"Close rejected{': ' + note if note else ''}"
            po.close_requested_by = po.close_requested_at = None
        po.updated_at = now
        await self.db.flush()
        return po

    # ── Editing / deleting a PO ────────────────────────────────────────────

    async def _po_blocker(self, po: PurchaseOrder, action: str, statuses: tuple[str, ...]) -> str | None:
        """Why this PO can't be edited / deleted now, or None. Once goods have
        been received against it, or its yarn has gone to a knitter, the PO
        is part of the stock and costing record and stays as it is."""
        if po.status not in statuses:
            return f"A PO that is {po.status.replace('_', ' ')} can't be {action}."
        if any((i.received_qty or 0) > 0 for i in po.items):
            return f"Goods have been received against this PO, so it can't be {action}. Cancel or close it instead."
        item_ids = [i.id for i in po.items]
        grn = (await self.db.execute(
            select(PurchaseEntry.entry_number)
            .outerjoin(PurchaseEntryItem, PurchaseEntryItem.purchase_entry_id == PurchaseEntry.id)
            .where(or_(PurchaseEntry.purchase_order_id == po.id, PurchaseEntryItem.po_item_id.in_(item_ids)))
            .limit(1)
        )).scalar_one_or_none()
        if grn:
            return f"GRN {grn} was made against this PO, so it can't be {action}. Delete that GRN first."
        from app.models.inventory import FabricProductionPoYarn
        yarn = (await self.db.execute(
            select(FabricProductionPoYarn.id).where(FabricProductionPoYarn.purchase_order_id == po.id).limit(1)
        )).scalar_one_or_none()
        if yarn:
            return f"Yarn on this PO has been sent to a knitter in fabric production, so it can't be {action}."
        return None

    @staticmethod
    def _po_snapshot(po: PurchaseOrder) -> dict:
        return {
            "vendor_id": po.vendor_id, "warehouse_id": po.warehouse_id, "order_date": po.order_date,
            "expected_date": po.expected_date, "notes": po.notes, "terms": po.terms, "status": po.status,
            "total_amount": po.total_amount,
            "items": "; ".join(
                f"{i.product_id}/{i.variant_id or '-'} {i.ordered_qty.normalize():f} @ {i.unit_price.normalize():f}"
                f" gst {i.gst_rate.normalize():f} disc {(i.discount_pct or 0):f}"
                for i in sorted(po.items, key=lambda i: str(i.id))
            ),
        }

    async def edit_purchase_order(
        self, po_id: UUID, body: PurchaseOrderEdit, company_id: UUID, user_id: UUID, can_approve: bool,
    ) -> PurchaseOrder | None:
        """Change any part of a PO (vendor, dates, lines) while nothing has
        been received against it. An approved PO edited by someone who can't
        approve goes back to draft for approval again."""
        from app.services.audit import record_audit
        po = await self.get_purchase_order(po_id, company_id)
        if not po:
            return None
        blocker = await self._po_blocker(po, "edited", ("draft", "approved"))
        if blocker:
            raise BusinessRulesError("PO_LOCKED", blocker)
        if not body.items:
            raise BusinessRulesError("PO_NO_ITEMS", "A purchase order needs at least one item.")
        for d in body.items:
            if d.ordered_qty <= 0 or d.unit_price < 0:
                raise BusinessRulesError("INVALID_QTY", "Each line needs a quantity above 0 and a rate of 0 or more.")
        await self._check_variants(body.items)
        before = self._po_snapshot(po)

        intrastate = body.intrastate if body.intrastate is not None else not (po.igst_amount or 0) > 0
        existing = {i.id: i for i in po.items}
        kept: set[UUID] = set()
        totals = dict(taxable_amount=Decimal("0"), cgst_amount=Decimal("0"), sgst_amount=Decimal("0"),
                      igst_amount=Decimal("0"), total_amount=Decimal("0"))
        for d in body.items:
            amounts = _compute_item_amounts(d.unit_price, d.ordered_qty, d.discount_pct, d.gst_rate, intrastate)
            fields = dict(
                product_id=d.product_id, variant_id=d.variant_id, unit_id=d.unit_id, ordered_qty=d.ordered_qty,
                unit_price=d.unit_price, discount_pct=d.discount_pct, gst_rate=d.gst_rate,
                tolerance_pct=d.tolerance_pct, notes=d.notes, **amounts,
            )
            if d.id is not None:
                item = existing.get(d.id)
                if item is None or d.id in kept:
                    raise BusinessRulesError("PO_ITEM_NOT_FOUND", "That line isn't on this PO.")
                for k, v in fields.items():
                    setattr(item, k, v)
                kept.add(d.id)
            else:
                po.items.append(PurchaseOrderItem(purchase_order_id=po.id, received_qty=Decimal("0"), **fields))
            for k in totals:
                totals[k] += amounts[k]
        for item_id, item in existing.items():
            if item_id not in kept:
                po.items.remove(item)   # delete-orphan removes the line

        po.vendor_id = body.vendor_id
        po.warehouse_id = body.warehouse_id
        po.order_date = body.order_date
        po.expected_date = body.expected_date
        po.notes = body.notes
        po.terms = body.terms
        for k, v in totals.items():
            setattr(po, k, v)
        if po.status == "approved" and not can_approve:
            po.status = "draft"
            po.approved_by = po.approved_at = None
        po.updated_at = datetime.now(timezone.utc)
        await self.db.flush()

        po = await self._reload_po(po.id)
        await record_audit(self.db, company_id=company_id, user_id=user_id, entity_type="purchase_order",
                           entity_id=po.id, action="update", old=before, new=self._po_snapshot(po))
        return po

    async def _reload_po(self, po_id: UUID) -> PurchaseOrder:
        self.db.expire_all()
        return (await self.db.execute(
            select(PurchaseOrder).where(PurchaseOrder.id == po_id)
            .options(selectinload(PurchaseOrder.vendor), selectinload(PurchaseOrder.items))
        )).scalar_one()

    async def delete_purchase_order(self, po_id: UUID, company_id: UUID, user_id: UUID) -> bool | None:
        """Remove a draft, approved or cancelled PO that nothing was received
        against. It is kept in the database (deleted_at) for the audit trail
        and so its number is never given out again, but no longer listed."""
        from app.services.audit import record_audit
        po = await self.get_purchase_order(po_id, company_id)
        if not po:
            return None
        blocker = await self._po_blocker(po, "deleted", ("draft", "approved", "cancelled"))
        if blocker:
            raise BusinessRulesError("PO_LOCKED", blocker)
        snapshot = self._po_snapshot(po)
        snapshot["po_number"] = po.po_number
        po.deleted_at = po.updated_at = datetime.now(timezone.utc)
        await self.db.flush()
        await record_audit(self.db, company_id=company_id, user_id=user_id, entity_type="purchase_order",
                           entity_id=po.id, action="delete", old=snapshot)
        return True

    # ── Purchase Entries (GRN) ─────────────────────────────────────────────

    async def list_purchase_entries(
        self,
        company_id: UUID,
        status: str | None = None,
        vendor_id: UUID | None = None,
        page: int = 1,
        page_size: int = 50,
        search: str | None = None,
    ) -> tuple[list[PurchaseEntry], int]:
        q = (
            select(PurchaseEntry)
            .where(PurchaseEntry.company_id == company_id)
            .options(selectinload(PurchaseEntry.vendor), selectinload(PurchaseEntry.items))
        )
        if status:
            q = q.where(PurchaseEntry.status == status)
        if vendor_id:
            q = q.where(PurchaseEntry.vendor_id == vendor_id)
        if search and search.strip():
            pat = like_contains(search.strip())
            q = q.where(
                PurchaseEntry.entry_number.ilike(pat, escape="\\")
                | PurchaseEntry.invoice_number.ilike(pat, escape="\\")
                | PurchaseEntry.vendor_id.in_(select(Vendor.id).where(
                    Vendor.company_id == company_id, Vendor.name.ilike(pat, escape="\\"))))

        total_result = await self.db.execute(select(func.count()).select_from(q.subquery()))
        total = total_result.scalar() or 0

        q = q.order_by(PurchaseEntry.created_at.desc()).offset((page - 1) * page_size).limit(page_size)
        result = await self.db.execute(q)
        return result.scalars().all(), total

    async def get_purchase_entry(self, entry_id: UUID, company_id: UUID) -> PurchaseEntry | None:
        result = await self.db.execute(
            select(PurchaseEntry)
            .where(PurchaseEntry.id == entry_id, PurchaseEntry.company_id == company_id)
            .options(selectinload(PurchaseEntry.vendor), selectinload(PurchaseEntry.items))
        )
        return result.scalar_one_or_none()

    async def _grn_intrastate(self, body: PurchaseEntryCreate, company_id: UUID) -> bool:
        """CGST + SGST or IGST: as on the PO when it carries tax; else the
        vendor's GSTIN state against the company's; CGST + SGST when unknown."""
        if body.purchase_order_id:
            po = (await self.db.execute(select(PurchaseOrder.cgst_amount, PurchaseOrder.igst_amount).where(
                PurchaseOrder.id == body.purchase_order_id, PurchaseOrder.company_id == company_id))).first()
            if po is not None and (po.igst_amount or 0) > 0:
                return False
            if po is not None and (po.cgst_amount or 0) > 0:
                return True
        from app.models.company import Company
        vendor_gstin = (await self.db.execute(
            select(Vendor.gstin).where(Vendor.id == body.vendor_id, Vendor.company_id == company_id))).scalar()
        company = (await self.db.execute(select(Company.gstin, Company.state_code).where(Company.id == company_id))).first()
        vendor_state = vendor_gstin[:2] if vendor_gstin and vendor_gstin[:2].isdigit() else None
        company_state = None
        if company is not None:
            if company.gstin and company.gstin[:2].isdigit():
                company_state = company.gstin[:2]
            elif company.state_code:
                company_state = f"{company.state_code:02d}"
        if vendor_state and company_state:
            return vendor_state == company_state
        return True

    async def create_purchase_entry(
        self,
        body: PurchaseEntryCreate,
        company_id: UUID,
        user_id: UUID,
    ) -> PurchaseEntry:
        # Goods already ordered on a PO can still come in after the vendor is
        # switched off; a new purchase without a PO can't.
        await require_active(self.db, company_id, warehouse_ids=[body.warehouse_id],
                             vendor_id=None if body.purchase_order_id else body.vendor_id)
        await require_known(self.db, company_id, product_ids=[i.product_id for i in body.items],
                            variant_ids=[i.variant_id for i in body.items])
        entry_number = await _next_sequence(self.db, "GRN", company_id, PurchaseEntry, PurchaseEntry.entry_number)
        now = datetime.now(timezone.utc)

        entry = PurchaseEntry(
            company_id=company_id,
            entry_number=entry_number,
            purchase_order_id=body.purchase_order_id,
            vendor_id=body.vendor_id,
            warehouse_id=body.warehouse_id,
            entry_date=body.entry_date,
            invoice_number=body.invoice_number,
            invoice_date=body.invoice_date,
            notes=body.notes,
            created_by=user_id,
            created_at=now,
            updated_at=now,
            status="confirmed",
            intrastate=await self._grn_intrastate(body, company_id),
        )
        self.db.add(entry)
        await self.db.flush()

        lines: list[tuple[Decimal, Decimal]] = []
        # One GRN can receive lines from several POs of the same vendor.
        received_po_ids = {body.purchase_order_id} if body.purchase_order_id else set()

        await self._take_sku_from_po_lines(body.items, company_id)
        await self._check_variants(body.items)
        for item_data in body.items:
            item_total = (item_data.accepted_qty * item_data.unit_price).quantize(Decimal("0.01"))

            inv_txn = None
            batch_id = None
            if item_data.accepted_qty > 0:
                # The accepted quantity becomes its own batch (FIFO layer) at
                # its landed cost: rate + this line's extra charges per unit.
                unit_cost = item_data.unit_price
                if item_data.additional_cost:
                    unit_cost = (item_data.unit_price + item_data.additional_cost / item_data.accepted_qty).quantize(Decimal("0.0001"))
                batch_id = await self._grn_batch(entry, body, item_data, unit_cost, company_id, user_id)
                inv_txn = await self.inv.receive(
                    ReceiveParams(
                        company_id=company_id,
                        product_id=item_data.product_id,
                        variant_id=item_data.variant_id,
                        warehouse_id=body.warehouse_id,
                        lot_id=batch_id,
                        quantity=item_data.accepted_qty,
                        unit_id=item_data.unit_id,
                        unit_cost=unit_cost,
                        material_type="raw_material",
                        transaction_date=body.entry_date,
                        reference_type="purchase_entry",
                        reference_id=entry.id,
                        notes=f"GRN {entry_number}",
                    ),
                    user_id=user_id,
                )
                await self.db.flush()

            # Excess Delivery (§6): the portion of this GRN's accepted_qty
            # that pushes the PO item's cumulative received_qty past its
            # ordered_qty - computed as a delta so a second over-delivery
            # against an already-exceeded PO item doesn't double-count.
            excess_qty = None
            po_item = None
            if item_data.po_item_id:
                # Only a line of one of this company's own POs.
                po_item_result = await self.db.execute(
                    select(PurchaseOrderItem)
                    .join(PurchaseOrder, PurchaseOrder.id == PurchaseOrderItem.purchase_order_id)
                    .where(PurchaseOrderItem.id == item_data.po_item_id, PurchaseOrder.company_id == company_id)
                )
                po_item = po_item_result.scalar_one_or_none()
                if po_item is None:
                    raise BusinessRulesError("NOT_FOUND", "PO line not found")
                if po_item:
                    old_cumulative = po_item.received_qty
                    new_cumulative = old_cumulative + item_data.accepted_qty
                    excess_qty = max(Decimal("0"), new_cumulative - po_item.ordered_qty) - max(Decimal("0"), old_cumulative - po_item.ordered_qty)
                    po_item.received_qty = new_cumulative
                    received_po_ids.add(po_item.purchase_order_id)

            # GST as on the vendor's bill: the rate given, else the PO line's.
            gst_rate = item_data.gst_rate if item_data.gst_rate is not None else (
                po_item.gst_rate if po_item is not None else Decimal("0"))
            entry_item = PurchaseEntryItem(
                purchase_entry_id=entry.id,
                po_item_id=item_data.po_item_id,
                product_id=item_data.product_id,
                variant_id=item_data.variant_id,
                unit_id=item_data.unit_id,
                received_qty=item_data.received_qty,
                accepted_qty=item_data.accepted_qty,
                rejected_qty=item_data.rejected_qty,
                unit_price=item_data.unit_price,
                total_amount=item_total,
                gst_rate=gst_rate,
                additional_cost=item_data.additional_cost or Decimal("0"),
                supplier_batch_no=item_data.supplier_batch_no,
                lot_id=batch_id,
                quality_status=item_data.quality_status,
                notes=item_data.notes,
                inv_transaction_id=inv_txn.id if inv_txn else None,
                excess_qty=excess_qty,
            )
            self.db.add(entry_item)
            lines.append((item_total, gst_rate))

        _set_grn_totals(entry, lines)
        entry.balance_amount = entry.total_amount
        await self.db.flush()

        # Update PO status if applicable
        if received_po_ids:
            po_result = await self.db.execute(
                select(PurchaseOrder)
                .where(PurchaseOrder.id.in_(received_po_ids))
                .options(selectinload(PurchaseOrder.items))
            )
            for po in po_result.scalars().all():
                if po.status in ("approved", "partial"):
                    self._apply_receipt_status(po, user_id, now)

        await self.db.flush()

        result = await self.db.execute(
            select(PurchaseEntry)
            .where(PurchaseEntry.id == entry.id)
            .options(selectinload(PurchaseEntry.vendor), selectinload(PurchaseEntry.items))
        )
        return result.scalar_one()

    async def _grn_batch(self, entry, body, item, unit_cost: Decimal, company_id: UUID, user_id: UUID) -> UUID | None:
        """Opens the batch a GRN line's accepted quantity is stocked into, with
        the supplier, invoice and fabric details it arrived with."""
        product = (await self.db.execute(select(Product).where(Product.id == item.product_id))).scalar_one_or_none()
        if product is None or product.product_type == "finished_good":
            return None
        variant = None
        if item.variant_id:
            variant = (await self.db.execute(
                select(ProductVariant).where(ProductVariant.id == item.variant_id).options(selectinload(ProductVariant.colour))
            )).scalar_one_or_none()
        lot = await self.inv.create_batch(
            company_id=company_id, product_id=product.id, variant_id=item.variant_id, material_type=product.product_type,
            unit_cost=unit_cost, source_type="purchase", source_id=entry.id, received_date=body.entry_date,
            warehouse_id=body.warehouse_id, user_id=user_id,
            supplier_id=body.vendor_id, invoice_number=body.invoice_number, invoice_date=body.invoice_date,
            supplier_batch_no=item.supplier_batch_no,
            quality_status={"accepted": "passed", "partial": "passed", "pending": "pending", "rejected": "failed"}.get(item.quality_status, "passed"),
            rejected_qty=item.rejected_qty or Decimal("0"),
            gsm=product.gsm, construction=product.construction or product.fabric_type,
            blend_composition=product.fabric_composition,
            diameter_inches=variant.dia if variant else None,
            colour=variant.colour.name if variant and variant.colour else None,
            notes=f"GRN {entry.entry_number}",
        )
        return lot.id

    async def update_purchase_entry(
        self, entry_id: UUID, body: PurchaseEntryUpdate, company_id: UUID, user_id: UUID,
    ) -> PurchaseEntry | None:
        """Corrects a saved GRN. Accepted = received - rejected; the GRN's own
        stock-in rows, the PO lines' received quantities and the PO status
        follow the change. Stock already used elsewhere can't be taken back,
        so a reduction below what is left in the warehouse is refused.
        """
        entry = (await self.db.execute(
            select(PurchaseEntry)
            .where(PurchaseEntry.id == entry_id, PurchaseEntry.company_id == company_id)
            .options(selectinload(PurchaseEntry.items))
        )).scalar_one_or_none()
        if not entry:
            return None
        if entry.status == "cancelled":
            raise BusinessRulesError("GRN_CANCELLED", "A cancelled GRN can't be edited")

        fields = body.model_fields_set
        if body.entry_date is not None:
            entry.entry_date = body.entry_date
        if "invoice_number" in fields:
            entry.invoice_number = body.invoice_number or None
        if "invoice_date" in fields:
            entry.invoice_date = body.invoice_date
        if "notes" in fields:
            entry.notes = body.notes or None

        items_by_id = {it.id: it for it in entry.items}
        touched_po_ids: set[UUID] = set()
        for upd in body.items:
            item = items_by_id.get(upd.id)
            if item is None:
                raise BusinessRulesError("GRN_ITEM_NOT_FOUND", "That line isn't on this GRN")
            if upd.received_qty < 0 or upd.rejected_qty < 0 or upd.unit_price < 0:
                raise BusinessRulesError("INVALID_QTY", "Quantities and price can't be negative")
            if upd.rejected_qty > upd.received_qty:
                raise BusinessRulesError("INVALID_QTY", "Rejected can't be more than received")

            new_accepted = upd.received_qty - upd.rejected_qty
            delta = new_accepted - item.accepted_qty
            if delta < 0:
                in_stock = await self.inv.get_balance(company_id, item.product_id, entry.warehouse_id, item.variant_id)
                if in_stock + delta < 0:
                    raise BusinessRulesError(
                        "STOCK_ALREADY_USED",
                        f"Only {in_stock.normalize()} of this item is left in the warehouse, so accepted can't drop by "
                        f"{(-delta).normalize()}. The rest has already been issued or sold.",
                    )

            txn = None
            if item.inv_transaction_id:
                txn = (await self.db.execute(
                    select(InventoryTransaction).where(InventoryTransaction.id == item.inv_transaction_id)
                )).scalar_one_or_none()
            extra = upd.additional_cost if upd.additional_cost is not None else (item.additional_cost or Decimal("0"))
            landed = (upd.unit_price + extra / new_accepted).quantize(Decimal("0.0001")) if new_accepted > 0 and extra else upd.unit_price
            if txn is not None and txn.lot_id is not None:
                # A batch that has already been issued keeps its cost: those
                # issues were valued at it. Its quantity can only drop to
                # what's still left of it.
                batch_left = Decimal((await self.db.execute(text(
                    "SELECT COALESCE(SUM(quantity * direction), 0) FROM inventory_transactions WHERE lot_id = :l"
                ), {"l": str(txn.lot_id)})).scalar() or 0)
                used = txn.quantity - batch_left
                if used > 0 and landed != txn.unit_cost:
                    raise BusinessRulesError(
                        "BATCH_ALREADY_USED",
                        f"{used.normalize():f} of this batch has already been issued at ₹{txn.unit_cost.normalize():f}, so its rate can't be changed now.")
                if new_accepted < used:
                    raise BusinessRulesError(
                        "STOCK_ALREADY_USED",
                        f"{used.normalize():f} of this batch has already been issued, so accepted can't go below that.")
            if new_accepted > 0 and txn is not None:
                txn.quantity = new_accepted
                txn.unit_cost = landed
                txn.total_cost = (new_accepted * landed).quantize(Decimal("0.01"))
                txn.transaction_date = entry.entry_date
                if txn.lot_id is not None:
                    await self.db.execute(text(
                        "UPDATE inventory_lots SET unit_cost = :c, rejected_qty = :r, received_date = :d WHERE id = :l"
                    ), {"c": landed, "r": upd.rejected_qty, "d": entry.entry_date, "l": str(txn.lot_id)})
            elif new_accepted > 0:
                txn = await self.inv.receive(
                    ReceiveParams(
                        company_id=company_id, product_id=item.product_id, variant_id=item.variant_id,
                        warehouse_id=entry.warehouse_id, quantity=new_accepted, unit_id=item.unit_id,
                        unit_cost=landed, material_type="raw_material",
                        transaction_date=entry.entry_date, reference_type="purchase_entry",
                        reference_id=entry.id, notes=f"GRN {entry.entry_number}",
                    ),
                    user_id=user_id,
                )
                item.inv_transaction_id = txn.id
            elif txn is not None:
                item.inv_transaction_id = None
                await self.db.flush()
                await self.db.delete(txn)

            if item.po_item_id and delta != 0:
                po_item = (await self.db.execute(
                    select(PurchaseOrderItem)
                    .join(PurchaseOrder, PurchaseOrder.id == PurchaseOrderItem.purchase_order_id)
                    .where(PurchaseOrderItem.id == item.po_item_id, PurchaseOrder.company_id == company_id)
                )).scalar_one_or_none()
                if po_item:
                    before_this_grn = po_item.received_qty - item.accepted_qty
                    po_item.received_qty = before_this_grn + new_accepted
                    item.excess_qty = (
                        max(Decimal("0"), po_item.received_qty - po_item.ordered_qty)
                        - max(Decimal("0"), before_this_grn - po_item.ordered_qty)
                    )
                    touched_po_ids.add(po_item.purchase_order_id)

            item.received_qty = upd.received_qty
            item.rejected_qty = upd.rejected_qty
            item.accepted_qty = new_accepted
            item.unit_price = upd.unit_price
            if upd.additional_cost is not None:
                item.additional_cost = upd.additional_cost
            if upd.gst_rate is not None:
                item.gst_rate = upd.gst_rate
            item.total_amount = (new_accepted * upd.unit_price).quantize(Decimal("0.01"))
            item.quality_status = (
                "accepted" if upd.rejected_qty == 0 else ("rejected" if new_accepted == 0 else "partial")
            )

        # Stock-in dates follow the GRN date even for lines not edited.
        if body.entry_date is not None:
            for item in entry.items:
                if item.inv_transaction_id:
                    await self.db.execute(
                        InventoryTransaction.__table__.update()
                        .where(InventoryTransaction.id == item.inv_transaction_id)
                        .values(transaction_date=entry.entry_date)
                    )

        if entry.items:   # an imported GRN with no lines keeps its amounts
            _set_grn_totals(entry, [(it.total_amount, it.gst_rate) for it in entry.items])
        from app.services.payables import debited_by_entry, settle
        paid = entry.paid_amount or Decimal("0")
        debited = (await debited_by_entry(self.db, [entry.id])).get(entry.id, Decimal("0"))
        if entry.total_amount < paid + debited:
            settled = f"₹{paid:,.2f} paid" + (f" and ₹{debited:,.2f} in debit notes" if debited else "")
            raise BusinessRulesError(
                "GRN_PAID", f"GRN {entry.entry_number} already has {settled} against it, so its value can't "
                f"go below ₹{paid + debited:,.2f} (this change makes it ₹{entry.total_amount:,.2f}).")
        settle(entry, debited)
        entry.updated_at = datetime.now(timezone.utc)
        await self.db.flush()

        if touched_po_ids:
            pos = (await self.db.execute(
                select(PurchaseOrder).where(PurchaseOrder.id.in_(touched_po_ids)).options(selectinload(PurchaseOrder.items))
            )).scalars().all()
            for po in pos:
                if po.status not in ("approved", "partial", "received", "close_requested"):
                    continue
                self._apply_receipt_status(po, user_id, entry.updated_at)
            await self.db.flush()

        return await self.get_purchase_entry(entry.id, company_id)

    async def delete_purchase_entry(self, entry_id: UUID, company_id: UUID, user_id: UUID) -> bool | None:
        """Take a GRN back out completely: its stock-in rows and batches go,
        and its PO lines count the goods as not received. Only while none of
        that stock has been issued, moved, reserved or paid for."""
        from app.models.finance import DebitNote, VendorPaymentAllocation
        from app.models.inventory import InventoryLot, LotMaterialAllocation
        from app.services.audit import record_audit

        entry = (await self.db.execute(
            select(PurchaseEntry)
            .where(PurchaseEntry.id == entry_id, PurchaseEntry.company_id == company_id)
            .options(selectinload(PurchaseEntry.items))
        )).scalar_one_or_none()
        if not entry:
            return None
        n = entry.entry_number
        if (entry.paid_amount or 0) > 0 or (await self.db.execute(
            select(VendorPaymentAllocation.id).where(VendorPaymentAllocation.purchase_entry_id == entry.id).limit(1)
        )).first():
            raise BusinessRulesError("GRN_IN_USE", f"A payment is recorded against GRN {n}. Remove the payment first.")
        if (await self.db.execute(select(DebitNote.id).where(DebitNote.purchase_entry_id == entry.id).limit(1))).first():
            raise BusinessRulesError("GRN_IN_USE", f"A debit note was raised against GRN {n}. Remove it first.")

        own_txns = (await self.db.execute(
            select(InventoryTransaction).where(
                InventoryTransaction.company_id == company_id,
                (InventoryTransaction.id.in_([i.inv_transaction_id for i in entry.items if i.inv_transaction_id]))
                | ((InventoryTransaction.reference_type == "purchase_entry") & (InventoryTransaction.reference_id == entry.id)),
            )
        )).scalars().all()
        own_ids = {t.id for t in own_txns}
        lot_ids = {t.lot_id for t in own_txns if t.lot_id} | {i.lot_id for i in entry.items if i.lot_id}
        if lot_ids:
            other = (await self.db.execute(
                select(func.count()).select_from(InventoryTransaction)
                .where(InventoryTransaction.lot_id.in_(lot_ids),
                       *([InventoryTransaction.id.notin_(own_ids)] if own_ids else []))
            )).scalar() or 0
            if other:
                raise BusinessRulesError(
                    "GRN_IN_USE", f"Stock from GRN {n} has already been issued, moved or adjusted, so it can't be deleted.")
            if (await self.db.execute(
                select(LotMaterialAllocation.id).where(LotMaterialAllocation.inventory_lot_id.in_(lot_ids)).limit(1)
            )).first():
                raise BusinessRulesError(
                    "GRN_IN_USE", f"Stock from GRN {n} is reserved for a production lot. Release it first.")
        for t in own_txns:
            if t.lot_id is None:
                left = await self.inv.get_balance(company_id, t.product_id, t.warehouse_id, t.variant_id)
                if left < t.quantity:
                    raise BusinessRulesError(
                        "GRN_IN_USE", f"Stock from GRN {n} has already been issued or sold, so it can't be deleted.")

        snapshot = {
            "entry_number": n, "purchase_order_id": entry.purchase_order_id, "vendor_id": entry.vendor_id,
            "warehouse_id": entry.warehouse_id, "entry_date": entry.entry_date,
            "invoice_number": entry.invoice_number, "total_amount": entry.total_amount,
            "items": "; ".join(
                f"{i.product_id}/{i.variant_id or '-'} accepted {i.accepted_qty.normalize():f} @ {i.unit_price.normalize():f}"
                for i in entry.items
            ),
        }
        received = {}   # PO line -> accepted quantity this GRN gave it
        for i in entry.items:
            if i.po_item_id and i.accepted_qty:
                received[i.po_item_id] = received.get(i.po_item_id, Decimal("0")) + i.accepted_qty

        try:
            async with self.db.begin_nested():
                await self.db.delete(entry)          # its lines go with it
                await self.db.flush()
                if own_ids:
                    await self.db.execute(delete(InventoryTransaction).where(InventoryTransaction.id.in_(own_ids)))
                if lot_ids:
                    await self.db.execute(delete(InventoryLot).where(
                        InventoryLot.id.in_(lot_ids), InventoryLot.company_id == company_id))
        except IntegrityError:
            raise BusinessRulesError(
                "GRN_IN_USE", f"Something else already uses the stock from GRN {n}, so it can't be deleted.")

        now = datetime.now(timezone.utc)
        if received:
            po_items = (await self.db.execute(
                select(PurchaseOrderItem)
                .join(PurchaseOrder, PurchaseOrder.id == PurchaseOrderItem.purchase_order_id)
                .where(PurchaseOrderItem.id.in_(received.keys()), PurchaseOrder.company_id == company_id)
            )).scalars().all()
            for pi in po_items:
                pi.received_qty = max(Decimal("0"), (pi.received_qty or 0) - received[pi.id])
            await self.db.flush()
            pos = (await self.db.execute(
                select(PurchaseOrder).where(PurchaseOrder.id.in_({pi.purchase_order_id for pi in po_items}))
                .options(selectinload(PurchaseOrder.items))
            )).scalars().all()
            for po in pos:
                await self.db.refresh(po, ["items"])
                if po.status in ("partial", "received", "close_requested"):
                    self._apply_receipt_status(po, user_id, now)
            await self.db.flush()

        await record_audit(self.db, company_id=company_id, user_id=user_id, entity_type="purchase_entry",
                           entity_id=entry_id, action="delete", old=snapshot)
        return True

    async def last_rate(self, company_id: UUID, product_id: UUID, vendor_id: UUID | None) -> dict | None:
        """The rate to suggest for a product: its latest PO or GRN rate from
        this vendor, else from any vendor, else the product's cost price."""
        from app.models.master import Product

        async def latest(for_vendor: UUID | None) -> dict | None:
            po_q = (
                select(PurchaseOrderItem.unit_price, PurchaseOrder.order_date.label("dated"), PurchaseOrder.po_number.label("ref"))
                .join(PurchaseOrder, PurchaseOrder.id == PurchaseOrderItem.purchase_order_id)
                .where(PurchaseOrder.company_id == company_id, PurchaseOrderItem.product_id == product_id,
                       PurchaseOrder.status != "cancelled", PurchaseOrder.deleted_at.is_(None))
            )
            grn_q = (
                select(PurchaseEntryItem.unit_price, PurchaseEntry.entry_date.label("dated"), PurchaseEntry.entry_number.label("ref"))
                .join(PurchaseEntry, PurchaseEntry.id == PurchaseEntryItem.purchase_entry_id)
                .where(PurchaseEntry.company_id == company_id, PurchaseEntryItem.product_id == product_id,
                       PurchaseEntry.status != "cancelled")
            )
            if for_vendor:
                po_q = po_q.where(PurchaseOrder.vendor_id == for_vendor)
                grn_q = grn_q.where(PurchaseEntry.vendor_id == for_vendor)
            po_q = po_q.order_by(PurchaseOrder.order_date.desc(), PurchaseOrder.created_at.desc())
            grn_q = grn_q.order_by(PurchaseEntry.entry_date.desc(), PurchaseEntry.created_at.desc())
            rows = [r for q in (po_q, grn_q) for r in (await self.db.execute(q.limit(1))).all()]
            if not rows:
                return None
            best = max(rows, key=lambda r: r.dated)
            return {"unit_price": best.unit_price, "source": best.ref, "date": best.dated, "same_vendor": for_vendor is not None}

        found = (await latest(vendor_id) if vendor_id else None) or await latest(None)
        if found:
            return found
        cost = (await self.db.execute(
            select(Product.cost_price).where(Product.id == product_id, Product.company_id == company_id)
        )).scalar_one_or_none()
        if cost is not None:
            return {"unit_price": cost, "source": "product cost price", "date": None, "same_vendor": False}
        return None
