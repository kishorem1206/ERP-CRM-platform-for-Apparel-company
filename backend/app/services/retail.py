"""Retail Sales: counter bills, estimates, retail customers and collections.

Money rules (see models/retail.py):
- Prices are GST-inclusive. Line net = MRP x qty, less the item discount,
  less the bill discount on what's left. GST is backed out of the net.
- Discounts must be 0 or between the configured minimum and maximum, per
  line, per bill and combined. Above the maximum only a user with
  retail.discount_approve may bill (recorded as the approver), and only
  when the settings allow it. The price is the master MRP, so a discount
  can't be slipped in by typing a lower price.
- A bill's value is a sale on its date; money received later against a
  credit bill is a collection, never a second sale.
"""
from datetime import date, datetime, timedelta, timezone
from decimal import ROUND_HALF_UP, Decimal
from uuid import UUID, uuid4

from sqlalchemy import func, or_, select, text
from sqlalchemy.ext.asyncio import AsyncSession
from sqlalchemy.orm import selectinload

from app.domain.business_rules import BusinessRulesError
from app.models.inventory import InventoryTransaction
from app.models.master import Product, ProductVariant, Warehouse
from app.models.retail import (
    RetailCoupon, RetailCouponRedemption, RetailCustomer, RetailEstimate, RetailEstimateItem, RetailInvoice,
    RetailInvoiceItem, RetailLoyaltyEntry, RetailPayment, RetailSettings, RetailSettingsAudit,
)
from app.schemas.inventory import IssueParams, ReceiveParams
from app.schemas.retail import (
    RetailCustomerCreate, RetailCustomerUpdate, RetailEstimateConvert, RetailEstimateCreate,
    RetailInvoiceCreate, RetailLineIn, RetailPaymentCreate, RetailSettingsUpdate,
)
from app.services.inventory import InventoryService
from app.services.retail_credit import RetailCreditMixin
from app.services.retail_engagement import RetailEngagementMixin
from app.services.numbering import hold_numbering

CENT = Decimal("0.01")
HUNDRED = Decimal("100")
# Clothing GST when a product has no HSN code: 5% up to ₹2,500 taxable value
# per piece, 18% above (rates in force from 22 Sep 2025).
APPAREL_GST_THRESHOLD = Decimal("2500")
ROUND_OFF_LIMIT = Decimal("5")


def _q(v: Decimal) -> Decimal:
    return Decimal(v).quantize(CENT, rounding=ROUND_HALF_UP)


def _apparel_gst(unit_price_incl: Decimal) -> Decimal:
    return Decimal("5") if unit_price_incl / Decimal("1.05") <= APPAREL_GST_THRESHOLD else Decimal("18")


def outstanding_of(inv) -> Decimal:
    """What the customer still owes on a bill: total less returns, less
    money kept (paid minus refunded). Nothing on a cancelled bill."""
    if inv.status != "active":
        return Decimal("0")
    return max(Decimal("0"), inv.total_amount - (inv.returned_amount or 0) - (inv.amount_paid - (inv.refunded_amount or 0)))


def refresh_payment_status(inv) -> None:
    inv.payment_status = _payment_status(
        inv.total_amount - (inv.returned_amount or 0), inv.amount_paid - (inv.refunded_amount or 0),
    )


def _payment_status(total: Decimal, paid: Decimal) -> str:
    if paid >= total:
        return "paid"
    return "partially_paid" if paid > 0 else "unpaid"


class RetailService(RetailCreditMixin, RetailEngagementMixin):
    def __init__(self, db: AsyncSession):
        self.db = db
        self.inv = InventoryService(db)

    # ── Numbering ──────────────────────────────────────────────────────────

    async def _next_number(self, model, column, prefix: str, company_id: UUID) -> str:
        """Next number in this document's own series (RE / RI / RR)."""
        await hold_numbering(self.db, company_id, f"retail:{prefix}")
        last = (await self.db.execute(
            select(func.max(column)).where(model.company_id == company_id, column.like(f"{prefix}%"))
        )).scalar()
        seq = int(last[len(prefix):]) + 1 if last and last[len(prefix):].isdigit() else 1
        return f"{prefix}{seq:05d}"

    # ── Settings ───────────────────────────────────────────────────────────

    async def get_settings(self, company_id: UUID) -> RetailSettings:
        s = await self.db.get(RetailSettings, company_id)
        if s is None:
            wh = (await self.db.execute(
                select(Warehouse.id).where(Warehouse.company_id == company_id)
                .order_by((Warehouse.material_type == "finished_good").desc().nulls_last(),
                          (Warehouse.code == "WH-FG").desc(), Warehouse.name)
                .limit(1)
            )).scalar_one_or_none()
            s = RetailSettings(
                company_id=company_id, warehouse_id=wh, min_discount_pct=Decimal("0"),
                max_discount_pct=Decimal("10"), default_discount_pct=Decimal("0"),
                allow_approved_override=True, credit_days=30, estimate_validity_days=7,
                updated_at=datetime.now(timezone.utc),
            )
            self.db.add(s)
            await self.db.flush()
        return s

    async def update_settings(self, body: RetailSettingsUpdate, company_id: UUID, user_id: UUID) -> RetailSettings:
        s = await self.get_settings(company_id)
        changes = body.model_dump(exclude_unset=True)
        new = {f: changes.get(f, getattr(s, f)) for f in ("min_discount_pct", "max_discount_pct", "default_discount_pct")}
        if new["min_discount_pct"] > new["max_discount_pct"]:
            raise BusinessRulesError("BAD_LIMITS", "Minimum discount can't be more than the maximum.")
        default = new["default_discount_pct"]
        if default and not (new["min_discount_pct"] <= default <= new["max_discount_pct"]):
            raise BusinessRulesError("BAD_LIMITS", "Default discount must be 0 or between the minimum and maximum.")
        if "warehouse_id" in changes and changes["warehouse_id"]:
            ok = (await self.db.execute(
                select(Warehouse.id).where(Warehouse.id == changes["warehouse_id"], Warehouse.company_id == company_id)
            )).scalar_one_or_none()
            if not ok:
                raise BusinessRulesError("NOT_FOUND", "Warehouse not found")
        now = datetime.now(timezone.utc)
        for field, value in changes.items():
            old = getattr(s, field)
            if old == value:
                continue
            self.db.add(RetailSettingsAudit(
                company_id=company_id, field=field,
                old_value=None if old is None else str(old), new_value=None if value is None else str(value),
                changed_by=user_id, changed_at=now,
            ))
            setattr(s, field, value)
        s.updated_at, s.updated_by = now, user_id
        await self.db.flush()
        return s

    async def settings_audit(self, company_id: UUID, limit: int = 50) -> list[RetailSettingsAudit]:
        return (await self.db.execute(
            select(RetailSettingsAudit).where(RetailSettingsAudit.company_id == company_id)
            .order_by(RetailSettingsAudit.changed_at.desc()).limit(limit)
        )).scalars().all()

    # ── Customers ──────────────────────────────────────────────────────────

    _CUSTOMER_STATS = """
        SELECT c.id,
               COUNT(i.id) AS purchase_count,
               COALESCE(SUM(i.total_amount - i.returned_amount), 0) AS total_spent,
               COALESCE(SUM(q.qty - COALESCE(rq.qty, 0)), 0) AS products_purchased,
               MAX(i.invoice_date) AS last_purchase_date,
               COALESCE(SUM(i.total_amount - i.returned_amount - i.amount_paid + i.refunded_amount), 0) AS outstanding
        FROM retail_customers c
        LEFT JOIN retail_invoices i ON i.customer_id = c.id AND i.status = 'active'
        LEFT JOIN (SELECT invoice_id, SUM(quantity) AS qty FROM retail_invoice_items GROUP BY invoice_id) q
               ON q.invoice_id = i.id
        LEFT JOIN (SELECT r.invoice_id, SUM(ri.quantity) AS qty FROM retail_return_items ri
                   JOIN retail_returns r ON r.id = ri.return_id GROUP BY r.invoice_id) rq
               ON rq.invoice_id = i.id
        WHERE c.company_id = :cid {where}
        GROUP BY c.id
    """

    async def customer_stats(self, company_id: UUID, customer_ids: list[UUID] | None = None) -> dict[UUID, dict]:
        where = "AND c.id = ANY(:ids)" if customer_ids is not None else ""
        params: dict = {"cid": str(company_id)}
        if customer_ids is not None:
            params["ids"] = [str(i) for i in customer_ids]
        rows = (await self.db.execute(text(self._CUSTOMER_STATS.format(where=where)), params)).mappings().all()
        return {r["id"]: dict(r) for r in rows}

    async def list_customers(
        self, company_id: UUID, search: str | None = None, city: str | None = None,
        birthday_month: int | None = None, sort: str = "recent", status: str | None = None,
        page: int = 1, page_size: int = 50,
    ) -> tuple[list[tuple[RetailCustomer, dict]], int]:
        filters = ["c.company_id = :cid"]
        params: dict = {"cid": str(company_id)}
        if search:
            filters.append("(c.name ILIKE :s OR c.mobile LIKE :s OR c.email ILIKE :s)")
            params["s"] = f"%{search.strip()}%"
        if city:
            filters.append("c.city ILIKE :city")
            params["city"] = city.strip()
        if birthday_month:
            filters.append("EXTRACT(MONTH FROM c.date_of_birth) = :bm")
            params["bm"] = birthday_month
        if status:
            filters.append("c.status = :status")
            params["status"] = status
        order = {
            "frequent": "purchase_count DESC, total_spent DESC",
            "spending": "total_spent DESC",
            "recent": "last_purchase_date DESC NULLS LAST, c.created_at DESC",
            "lapsed": "last_purchase_date ASC NULLS FIRST",
            "products": "products_purchased DESC",
            "outstanding": "outstanding DESC",
            "name": "c.name",
            "newest": "c.created_at DESC",
        }.get(sort, "c.created_at DESC")
        base = f"""
            SELECT c.id,
                   COUNT(i.id) AS purchase_count,
                   COALESCE(SUM(i.total_amount - i.returned_amount), 0) AS total_spent,
                   COALESCE(SUM(q.qty - COALESCE(rq.qty, 0)), 0) AS products_purchased,
                   MAX(i.invoice_date) AS last_purchase_date,
                   COALESCE(SUM(i.total_amount - i.returned_amount - i.amount_paid + i.refunded_amount), 0) AS outstanding
            FROM retail_customers c
            LEFT JOIN retail_invoices i ON i.customer_id = c.id AND i.status = 'active'
            LEFT JOIN (SELECT invoice_id, SUM(quantity) AS qty FROM retail_invoice_items GROUP BY invoice_id) q
                   ON q.invoice_id = i.id
            LEFT JOIN (SELECT r.invoice_id, SUM(ri.quantity) AS qty FROM retail_return_items ri
                       JOIN retail_returns r ON r.id = ri.return_id GROUP BY r.invoice_id) rq
                   ON rq.invoice_id = i.id
            WHERE {" AND ".join(filters)}
            GROUP BY c.id
        """
        total = (await self.db.execute(text(f"SELECT COUNT(*) FROM ({base}) t"), params)).scalar() or 0
        rows = (await self.db.execute(
            text(f"{base} ORDER BY {order} LIMIT :lim OFFSET :off"),
            {**params, "lim": page_size, "off": (page - 1) * page_size},
        )).mappings().all()
        ids = [r["id"] for r in rows]
        customers = {c.id: c for c in (await self.db.execute(
            select(RetailCustomer).where(RetailCustomer.id.in_(ids))
        )).scalars().all()} if ids else {}
        return [(customers[r["id"]], dict(r)) for r in rows], total

    async def get_customer(self, customer_id: UUID, company_id: UUID) -> RetailCustomer | None:
        return (await self.db.execute(
            select(RetailCustomer).where(RetailCustomer.id == customer_id, RetailCustomer.company_id == company_id)
        )).scalar_one_or_none()

    async def find_by_mobile(self, mobile: str, company_id: UUID) -> RetailCustomer | None:
        return (await self.db.execute(
            select(RetailCustomer).where(RetailCustomer.company_id == company_id, RetailCustomer.mobile == mobile)
        )).scalar_one_or_none()

    async def create_customer(self, body: RetailCustomerCreate, company_id: UUID, user_id: UUID) -> RetailCustomer:
        existing = await self.find_by_mobile(body.mobile, company_id)
        if existing:
            raise BusinessRulesError("DUPLICATE_MOBILE", f"{existing.name} is already registered with mobile {body.mobile}")
        data = {k: (v.strip() or None) if isinstance(v, str) else v for k, v in body.model_dump().items()}
        data["name"] = body.name.strip()
        c = RetailCustomer(company_id=company_id, created_by=user_id, created_at=datetime.now(timezone.utc), **data)
        self.db.add(c)
        await self.db.flush()
        return c

    async def update_customer(self, customer_id: UUID, body: RetailCustomerUpdate, company_id: UUID) -> RetailCustomer | None:
        c = await self.get_customer(customer_id, company_id)
        if not c:
            return None
        changes = body.model_dump(exclude_unset=True)
        if changes.get("mobile") and changes["mobile"] != c.mobile:
            other = await self.find_by_mobile(changes["mobile"], company_id)
            if other:
                raise BusinessRulesError("DUPLICATE_MOBILE", f"{other.name} is already registered with mobile {changes['mobile']}")
        for k, v in changes.items():
            setattr(c, k, (v.strip() or None) if isinstance(v, str) and k != "name" else v)
        c.updated_at = datetime.now(timezone.utc)
        await self.db.flush()
        return c

    # ── Products for the billing search ────────────────────────────────────

    async def search_products(self, company_id: UUID, search: str, limit: int = 30) -> list[dict]:
        settings = await self.get_settings(company_id)
        # One row per size/colour variant, plus a product-level row for stock
        # recorded without a size (e.g. production output) or a product
        # that has no variants at all.
        rows = (await self.db.execute(text("""
            WITH matched AS (
                SELECT p.* FROM products p
                WHERE p.company_id = :cid AND p.product_type = 'finished_good' AND p.is_active
                  AND p.deleted_at IS NULL AND p.merged_into_id IS NULL
                  AND (:s = '' OR p.name ILIKE :like OR p.code ILIKE :like OR EXISTS (
                        SELECT 1 FROM product_variants v WHERE v.product_id = p.id
                          AND (v.sku ILIKE :like OR v.barcode = :s)))
            ), sellable AS (
                SELECT p.id AS product_id, v.id AS variant_id, p.name, v.sku, v.barcode,
                       sz.name AS size, co.name AS colour, COALESCE(v.mrp, p.mrp) AS mrp, p.hsn_id,
                       (v.barcode = :s) AS barcode_hit,
                       COALESCE((SELECT SUM(t.quantity * t.direction) FROM inventory_transactions t
                                 WHERE t.product_id = p.id AND t.warehouse_id = CAST(:wh AS UUID)
                                   AND t.variant_id = v.id), 0) AS in_stock
                FROM matched p
                JOIN product_variants v ON v.product_id = p.id AND v.is_active
                LEFT JOIN sizes sz ON sz.id = v.size_id
                LEFT JOIN colours co ON co.id = v.colour_id
                WHERE :s = '' OR p.name ILIKE :like OR p.code ILIKE :like OR v.sku ILIKE :like OR v.barcode = :s
                UNION ALL
                SELECT p.id, NULL, p.name, NULL, NULL, NULL, NULL, p.mrp, p.hsn_id, FALSE,
                       COALESCE((SELECT SUM(t.quantity * t.direction) FROM inventory_transactions t
                                 WHERE t.product_id = p.id AND t.warehouse_id = CAST(:wh AS UUID)
                                   AND t.variant_id IS NULL), 0)
                FROM matched p
            )
            SELECT s.product_id, s.variant_id, s.name, s.sku, s.barcode, s.size, s.colour, s.mrp,
                   h.gst_rate, h.hsn AS hsn_code, s.in_stock
            FROM sellable s
            LEFT JOIN hsn_codes h ON h.id = s.hsn_id
            WHERE s.variant_id IS NOT NULL OR s.in_stock <> 0
               OR NOT EXISTS (SELECT 1 FROM product_variants v WHERE v.product_id = s.product_id AND v.is_active)
            ORDER BY COALESCE(s.barcode_hit, FALSE) DESC, (s.in_stock > 0) DESC, s.name, s.size NULLS FIRST
            LIMIT :lim
        """), {"cid": str(company_id), "wh": str(settings.warehouse_id) if settings.warehouse_id else None,
               "s": search.strip(), "like": f"%{search.strip()}%", "lim": limit})).mappings().all()
        out = []
        for r in rows:
            d = dict(r)
            mrp = d["mrp"]
            d["gst_rate"] = d["gst_rate"] if d["gst_rate"] is not None else (_apparel_gst(mrp) if mrp else Decimal("5"))
            out.append(d)
        return out

    # ── Pricing a bill ─────────────────────────────────────────────────────

    async def _price(
        self, lines: list[RetailLineIn], bill_discount_pct: Decimal, company_id: UUID,
        user_id: UUID, can_approve: bool, *, customer: RetailCustomer | None = None,
        coupon_code: str | None = None, redeem_points: int = 0, on: date | None = None,
        round_off: Decimal | None = None, agreed: list[tuple[Decimal, Decimal]] | None = None,
    ) -> tuple[list[dict], dict]:
        """Lines and totals for a bill or estimate, after checking discounts.

        `agreed` (billing a retail order's packing lists): per line, the
        price and bill discount agreed on the order. The line is billed at
        that price, not today's MRP, and its discounts — checked (and approved
        if need be) when the order was taken — are not checked again.

        Order: item discount, bill discount (staff discounts, held to the
        min/max limits), then the coupon on the lines it covers, then loyalty
        points across the bill; GST is backed out of each line's final amount.
        """
        settings = await self.get_settings(company_id)
        lo, hi = settings.min_discount_pct, settings.max_discount_pct
        needs_approval = False
        on = on or date.today()

        def check(pct: Decimal, what: str) -> None:
            nonlocal needs_approval
            if agreed is not None:
                return
            if pct and pct < lo:
                raise BusinessRulesError("DISCOUNT_TOO_LOW", f"{what} discount must be 0 or at least {lo}%.")
            if pct > hi:
                needs_approval = True

        bill = Decimal(bill_discount_pct)
        check(bill, "Bill")
        products = {p.id: p for p in (await self.db.execute(
            select(Product).where(Product.company_id == company_id, Product.id.in_({l.product_id for l in lines}))
            .options(selectinload(Product.hsn), selectinload(Product.variants))
        )).scalars().all()}
        variant_ids = {l.variant_id for l in lines if l.variant_id}
        variants = {v.id: v for v in (await self.db.execute(
            select(ProductVariant).where(ProductVariant.id.in_(variant_ids))
            .options(selectinload(ProductVariant.size), selectinload(ProductVariant.colour))
        )).scalars().all()} if variant_ids else {}

        priced: list[dict] = []
        categories: list = []
        for i, line in enumerate(lines):
            product = products.get(line.product_id)
            if not product or product.deleted_at is not None:
                raise BusinessRulesError("NOT_FOUND", "A product on this bill was not found")
            variant = variants.get(line.variant_id) if line.variant_id else None
            if line.variant_id and (not variant or variant.product_id != product.id):
                raise BusinessRulesError("NOT_FOUND", f"Size/colour not found for {product.name}")
            mrp = (variant.mrp if variant else None) or product.mrp
            price = Decimal(mrp) if mrp else line.unit_price
            line_bill = bill
            if agreed is not None:
                price, line_bill = agreed[i]
            if not price:
                raise BusinessRulesError("PRICE_REQUIRED", f"{product.name} has no MRP — enter its price")
            item_pct = Decimal(line.item_discount_pct)
            check(item_pct, "Item")
            combined = HUNDRED - (HUNDRED - item_pct) * (HUNDRED - line_bill) / HUNDRED
            if combined > hi and agreed is None:
                needs_approval = True
            qty = Decimal(line.quantity)
            gross = _q(price * qty)
            after_item = _q(gross * (HUNDRED - item_pct) / HUNDRED)
            net = _q(after_item * (HUNDRED - line_bill) / HUNDRED)
            label = product.name
            if variant:
                bits = [b for b in (variant.size.name if variant.size else None, variant.colour.name if variant.colour else None) if b]
                label = f"{product.name} ({' / '.join(bits)})" if bits else f"{product.name} ({variant.sku})"
            priced.append({
                "product_id": product.id, "variant_id": variant.id if variant else None,
                "description": label[:300], "hsn_code": product.hsn.hsn if product.hsn else None,
                "quantity": qty, "unit_price": _q(price), "gross_amount": gross,
                "item_discount_pct": item_pct, "gst_rate": Decimal(product.hsn.gst_rate) if product.hsn else _apparel_gst(price),
                "net_amount": net, "sort_order": i, "unit_id": product.unit_id,
            })
            categories.append(product.category_id)

        if needs_approval and not (can_approve and settings.allow_approved_override):
            raise BusinessRulesError(
                "DISCOUNT_TOO_HIGH",
                f"Discount above the {hi}% maximum needs a manager's approval."
                if settings.allow_approved_override else f"Discount can't be more than {hi}%.",
            )
        staff_discount = sum((l["gross_amount"] - l["net_amount"] for l in priced), Decimal("0"))

        # Coupon: only on the lines it covers.
        coupon, coupon_discount = None, Decimal("0")
        if coupon_code and coupon_code.strip():
            coupon = await self.find_usable_coupon(coupon_code, company_id, customer, on)
            covered = [
                i for i, l in enumerate(priced)
                if (not coupon.product_ids and not coupon.category_ids)
                or l["product_id"] in coupon.product_ids or (categories[i] and categories[i] in coupon.category_ids)
            ]
            base = sum((priced[i]["net_amount"] for i in covered), Decimal("0"))
            if not covered:
                raise BusinessRulesError("COUPON_NOT_APPLICABLE", f"Coupon {coupon.code} doesn't apply to any item on this bill.")
            if base < coupon.min_purchase:
                raise BusinessRulesError("COUPON_MIN_PURCHASE", f"Coupon {coupon.code} needs a purchase of at least ₹{coupon.min_purchase:,.0f}.")
            coupon_discount = (
                _q(base * coupon.discount_value / HUNDRED) if coupon.discount_type == "percent"
                else min(_q(coupon.discount_value), base)
            )
            if coupon.max_discount is not None:
                coupon_discount = min(coupon_discount, _q(coupon.max_discount))
            self._spread(priced, covered, coupon_discount)

        # Loyalty points: across the bill, up to the configured share of it.
        points_discount = Decimal("0")
        if redeem_points:
            if not settings.loyalty_enabled:
                raise BusinessRulesError("LOYALTY_OFF", "The loyalty programme is switched off.")
            if not customer:
                raise BusinessRulesError("CUSTOMER_REQUIRED", "Pick the customer to redeem their points.")
            await self.expire_points(customer, on)
            if redeem_points > customer.loyalty_points:
                raise BusinessRulesError("NOT_ENOUGH_POINTS", f"{customer.name} has only {customer.loyalty_points} points.")
            if redeem_points < settings.min_redeem_points:
                raise BusinessRulesError("BELOW_MIN_POINTS", f"At least {settings.min_redeem_points} points must be redeemed at a time.")
            payable = sum((l["net_amount"] for l in priced), Decimal("0"))
            cap = _q(payable * settings.max_redeem_pct / HUNDRED)
            points_discount = _q(Decimal(redeem_points) * settings.point_value)
            if points_discount > cap:
                most = int(cap / settings.point_value)
                raise BusinessRulesError(
                    "TOO_MANY_POINTS",
                    f"Points can pay at most {settings.max_redeem_pct:g}% of this bill — up to {most} points.",
                )
            self._spread(priced, list(range(len(priced))), points_discount)

        for l in priced:
            net = l["net_amount"]
            taxable = _q(net * HUNDRED / (HUNDRED + l["gst_rate"]))
            gst = net - taxable
            cgst = _q(gst / 2)
            l.update(discount_amount=l["gross_amount"] - net, taxable_amount=taxable, cgst_amount=cgst, sgst_amount=gst - cgst)

        exact = sum((l["net_amount"] for l in priced), Decimal("0"))
        if round_off is None:
            total = exact.quantize(Decimal("1"), rounding=ROUND_HALF_UP)
        else:
            # The cashier's round off: up to ₹5 either way, outside GST.
            ro = _q(Decimal(round_off))
            if abs(ro) > ROUND_OFF_LIMIT:
                raise BusinessRulesError("ROUND_OFF_TOO_BIG", f"Round off can be at most ₹{ROUND_OFF_LIMIT:g} either way.")
            total = exact + ro
            if total < 0:
                raise BusinessRulesError("ROUND_OFF_TOO_BIG", "Round off can't take the bill below zero.")

        # Points this bill earns (on what's paid, outside excluded categories).
        points_earned = 0
        if settings.loyalty_enabled and customer and total >= settings.min_bill_for_points:
            excluded = set(settings.loyalty_excluded_category_ids or [])
            eligible = sum((l["net_amount"] for i, l in enumerate(priced) if categories[i] not in excluded), Decimal("0"))
            points_earned = int(eligible / settings.amount_per_point) if settings.amount_per_point else 0

        totals = {
            "bill_discount_pct": bill,
            "gross_amount": sum((l["gross_amount"] for l in priced), Decimal("0")),
            "discount_amount": staff_discount,
            "taxable_amount": sum((l["taxable_amount"] for l in priced), Decimal("0")),
            "cgst_amount": sum((l["cgst_amount"] for l in priced), Decimal("0")),
            "sgst_amount": sum((l["sgst_amount"] for l in priced), Decimal("0")),
            "round_off": total - exact,
            "total_amount": total,
            "discount_approved_by": user_id if needs_approval else None,
        }
        benefits = {
            "coupon": coupon, "coupon_discount": coupon_discount,
            "points_redeemed": redeem_points if points_discount else 0, "points_discount": points_discount,
            "points_earned": points_earned,
        }
        return priced, {**totals, "_benefits": benefits}

    @staticmethod
    def _spread(priced: list[dict], idxs: list[int], amount: Decimal) -> None:
        """Take `amount` off the given lines in proportion to their amounts;
        the last line absorbs the rounding."""
        base = sum((priced[i]["net_amount"] for i in idxs), Decimal("0"))
        if amount <= 0 or base <= 0:
            return
        left = amount
        for n, i in enumerate(idxs):
            share = left if n == len(idxs) - 1 else min(_q(amount * priced[i]["net_amount"] / base), left)
            share = min(share, priced[i]["net_amount"])
            priced[i]["net_amount"] -= share
            left -= share

    # ── Invoices ───────────────────────────────────────────────────────────

    def _invoice_query(self):
        return select(RetailInvoice).options(
            selectinload(RetailInvoice.items), selectinload(RetailInvoice.payments),
            selectinload(RetailInvoice.customer),
        )

    async def get_invoice(self, invoice_id: UUID, company_id: UUID) -> RetailInvoice | None:
        return (await self.db.execute(
            self._invoice_query().where(RetailInvoice.id == invoice_id, RetailInvoice.company_id == company_id)
        )).scalar_one_or_none()

    async def list_invoices(
        self, company_id: UUID, search: str | None = None, payment_mode: str | None = None,
        payment_status: str | None = None, customer_id: UUID | None = None,
        from_date: date | None = None, to_date: date | None = None, include_cancelled: bool = True,
        page: int = 1, page_size: int = 50,
    ) -> tuple[list[RetailInvoice], int]:
        q = select(RetailInvoice).where(RetailInvoice.company_id == company_id).options(selectinload(RetailInvoice.customer))
        if search:
            like = f"%{search.strip()}%"
            q = q.outerjoin(RetailCustomer, RetailCustomer.id == RetailInvoice.customer_id).where(or_(
                RetailInvoice.invoice_number.ilike(like), RetailCustomer.name.ilike(like), RetailCustomer.mobile.like(like),
            ))
        if payment_mode:
            q = q.where(RetailInvoice.payment_mode == payment_mode)
        if payment_status:
            q = q.where(RetailInvoice.payment_status == payment_status, RetailInvoice.status == "active")
        if customer_id:
            q = q.where(RetailInvoice.customer_id == customer_id)
        if from_date:
            q = q.where(RetailInvoice.invoice_date >= from_date)
        if to_date:
            q = q.where(RetailInvoice.invoice_date <= to_date)
        if not include_cancelled:
            q = q.where(RetailInvoice.status == "active")
        total = (await self.db.execute(select(func.count()).select_from(q.subquery()))).scalar() or 0
        rows = (await self.db.execute(
            q.order_by(RetailInvoice.invoice_date.desc(), RetailInvoice.invoice_number.desc())
            .offset((page - 1) * page_size).limit(page_size)
        )).scalars().all()
        return rows, total

    async def create_invoice(
        self, body: RetailInvoiceCreate, company_id: UUID, user_id: UUID, can_approve: bool, *,
        agreed: list[tuple[Decimal, Decimal]] | None = None, booked: list[dict] | None = None,
        advances: list | None = None, warehouse_id: UUID | None = None, approved_by: UUID | None = None,
    ) -> RetailInvoice:
        """A retail bill. Counter bills issue their stock here. A bill made
        from retail packing lists passes `booked` (per line: the packing
        line's stock entry, cost, unit and id — its stock already left at
        packing), `agreed` (the order's prices and discounts), the order's
        `advances` (moved onto the bill first, as payments dated when they
        were received) and the packing `warehouse_id`."""
        if body.client_ref:
            existing = (await self.db.execute(
                select(RetailInvoice.id).where(RetailInvoice.company_id == company_id, RetailInvoice.client_ref == body.client_ref)
            )).scalar_one_or_none()
            if existing:   # the same bill submitted twice — hand back the first one
                return await self.get_invoice(existing, company_id)
        customer = None
        if body.customer_id:
            # Locked so two bills can't spend the same points at once.
            customer = (await self.db.execute(
                select(RetailCustomer).where(RetailCustomer.id == body.customer_id, RetailCustomer.company_id == company_id)
                .with_for_update()
            )).scalar_one_or_none()
            if not customer:
                raise BusinessRulesError("NOT_FOUND", "Customer not found")
        if body.payment_mode == "credit" and not customer:
            raise BusinessRulesError("CUSTOMER_REQUIRED", "A credit bill needs a registered customer.")
        settings = await self.get_settings(company_id)
        if not settings.warehouse_id:
            raise BusinessRulesError("NO_WAREHOUSE", "Set the retail stock warehouse in Retail Settings first.")

        today = body.invoice_date or date.today()
        lines, totals = await self._price(
            body.items, body.bill_discount_pct, company_id, user_id, can_approve,
            customer=customer, coupon_code=body.coupon_code, redeem_points=body.redeem_points, on=today,
            round_off=body.round_off, agreed=agreed,
        )
        benefits = totals.pop("_benefits")
        if approved_by and not totals["discount_approved_by"]:
            totals["discount_approved_by"] = approved_by   # approved on the order
        warehouse = warehouse_id or settings.warehouse_id
        if booked:
            for line, b in zip(lines, booked):
                line["unit_id"] = b["unit_id"] or line["unit_id"]
        # Every line needs a unit for the stock ledger: the product's own, else
        # the unit its stock was recorded in. Checked before anything is saved.
        for line in lines:
            if not line["unit_id"]:
                line["unit_id"] = (await self.db.execute(
                    select(InventoryTransaction.unit_id).where(
                        InventoryTransaction.product_id == line["product_id"], InventoryTransaction.company_id == company_id,
                    ).order_by(InventoryTransaction.created_at.desc()).limit(1)
                )).scalar_one_or_none()
            if not line["unit_id"]:
                raise BusinessRulesError("NO_UNIT", f"{line['description']} has no unit set in the product master")
        coupon = benefits["coupon"]
        total = totals["total_amount"]
        # The order's advances pay first; then cash pays the rest, or a credit
        # bill takes what's paid now.
        from_advances: list[tuple] = []
        left = total
        for adv in advances or []:
            usable = adv.amount - adv.applied_amount - adv.refunded_amount
            take = min(usable, left)
            if take > 0:
                from_advances.append((adv, take))
                left -= take
        prepaid = total - left
        extra = left if body.payment_mode == "cash" else _q(body.amount_paid_now or Decimal("0"))
        if extra > left:
            raise BusinessRulesError("OVERPAID", "Amount paid can't be more than the bill total"
                                     + (" less the advance." if prepaid else "."))
        paid_now = prepaid + extra
        now = datetime.now(timezone.utc)
        number = await self._next_number(RetailInvoice, RetailInvoice.invoice_number, "RI", company_id)
        invoice = RetailInvoice(
            company_id=company_id, invoice_number=number, client_ref=body.client_ref,
            customer_id=customer.id if customer else None, invoice_date=today,
            warehouse_id=warehouse, payment_mode=body.payment_mode,
            payment_status=_payment_status(total, paid_now), amount_paid=paid_now,
            due_date=today + timedelta(days=settings.credit_days) if body.payment_mode == "credit" else None,
            status="active", estimate_id=body.estimate_id, notes=body.notes,
            coupon_id=coupon.id if coupon else None, coupon_discount=benefits["coupon_discount"],
            points_redeemed=benefits["points_redeemed"], points_discount=benefits["points_discount"],
            points_earned=benefits["points_earned"],
            created_by=user_id, created_at=now, **totals,
        )
        self.db.add(invoice)
        await self.db.flush()
        if coupon:
            self.db.add(RetailCouponRedemption(
                company_id=company_id, coupon_id=coupon.id, invoice_id=invoice.id,
                customer_id=customer.id if customer else None, discount_amount=benefits["coupon_discount"],
                status="active", created_at=now,
            ))
        if benefits["points_redeemed"]:
            self._add_points(customer, "redeemed", -benefits["points_redeemed"], user_id,
                             invoice_id=invoice.id, reason=f"Redeemed on {number}")

        for n, line in enumerate(lines):
            if booked:   # billed from a packing list: its stock already left there
                b = booked[n]
                unit_id = line.pop("unit_id")
                self.db.add(RetailInvoiceItem(
                    invoice_id=invoice.id, unit_id=unit_id, unit_cost=b["unit_cost"],
                    inv_transaction_id=b["inv_transaction_id"], packing_item_id=b["packing_item_id"], **line,
                ))
                continue
            if line["variant_id"] is None:
                # Unsized stock only — not the product's per-size stock.
                unsized = (await self.db.execute(text("""
                    SELECT COALESCE(SUM(quantity * direction), 0) FROM inventory_transactions
                    WHERE company_id = :cid AND product_id = :pid AND warehouse_id = :wh AND variant_id IS NULL
                """), {"cid": str(company_id), "pid": str(line["product_id"]), "wh": str(settings.warehouse_id)})).scalar()
                if Decimal(unsized) < line["quantity"]:
                    raise BusinessRulesError(
                        "INSUFFICIENT_STOCK",
                        f"Only {Decimal(unsized).normalize():f} of {line['description']} in stock (without a size).",
                        available=Decimal(unsized), shortage=line["quantity"] - Decimal(unsized),
                    )
            unit_id = line.pop("unit_id")
            if not unit_id:
                raise BusinessRulesError("NO_UNIT", f"{line['description']} has no unit set in the product master")
            # Oldest stock first (FIFO); the line keeps what it cost per unit.
            txns, cost = await self.inv.issue_costed(IssueParams(
                company_id=company_id, product_id=line["product_id"], variant_id=line["variant_id"],
                warehouse_id=settings.warehouse_id, quantity=line["quantity"], unit_id=unit_id,
                unit_cost=Decimal("0"), material_type="finished_good", transaction_date=today,
                reference_type="retail_invoice", reference_id=invoice.id, notes=f"Retail bill {number}",
            ), user_id=user_id, exact_variant=True)   # an unsized line takes unsized stock only
            txn = txns[0]
            self.db.add(RetailInvoiceItem(
                invoice_id=invoice.id, unit_id=unit_id, unit_cost=cost, inv_transaction_id=txn.id, **line,
            ))
        for adv, take in from_advances:
            # The advance's own receipt (batch = the advance), dated when received.
            adv.applied_amount += take
            self.db.add(RetailPayment(
                batch_ref=adv.id, company_id=company_id, invoice_id=invoice.id, payment_date=adv.advance_date,
                amount=take, mode=adv.mode, reference=adv.reference, status="active", created_by=user_id,
                created_at=now, receipt_number=adv.receipt_number,
            ))
        if extra > 0:
            pay_id = uuid4()
            self.db.add(RetailPayment(
                id=pay_id, batch_ref=pay_id,
                company_id=company_id, invoice_id=invoice.id, payment_date=today, amount=extra,
                mode=body.collection_mode, status="active", created_by=user_id, created_at=now,
                receipt_number=await self._next_number(RetailPayment, RetailPayment.receipt_number, "RR", company_id),
            ))
        if customer and invoice.payment_status == "paid":
            await self._award_points(invoice, customer, settings, user_id)
        await self.db.flush()
        return await self.get_invoice(invoice.id, company_id)

    async def record_payment(
        self, invoice_id: UUID, body: RetailPaymentCreate, company_id: UUID, user_id: UUID,
    ) -> RetailInvoice | None:
        invoice = await self.get_invoice(invoice_id, company_id)
        if not invoice:
            return None
        if body.client_ref and any(p.client_ref == body.client_ref for p in invoice.payments):
            return invoice     # same collection submitted twice
        if invoice.status != "active":
            raise BusinessRulesError("CANCELLED", "This bill is cancelled.")
        outstanding = outstanding_of(invoice)
        amount = _q(body.amount)
        if outstanding <= 0:
            raise BusinessRulesError("ALREADY_PAID", "This bill is already fully paid.")
        if amount > outstanding:
            raise BusinessRulesError("OVERPAID", f"Only ₹{outstanding} is outstanding on this bill.")
        pay_id = uuid4()
        self.db.add(RetailPayment(
            id=pay_id, batch_ref=pay_id,
            company_id=company_id, invoice_id=invoice.id, client_ref=body.client_ref,
            payment_date=body.payment_date or date.today(), amount=amount, mode=body.mode,
            reference=body.reference, status="active", created_by=user_id, created_at=datetime.now(timezone.utc),
            receipt_number=await self._next_number(RetailPayment, RetailPayment.receipt_number, "RR", company_id),
        ))
        invoice.amount_paid = invoice.amount_paid + amount
        refresh_payment_status(invoice)
        if invoice.payment_status == "paid" and invoice.customer_id:
            # Credit bills earn their points once the money is in.
            customer = (await self.db.execute(
                select(RetailCustomer).where(RetailCustomer.id == invoice.customer_id).with_for_update()
            )).scalar_one()
            await self._award_points(invoice, customer, await self.get_settings(company_id), user_id)
        await self.db.flush()
        self.db.expire(invoice)
        return await self.get_invoice(invoice_id, company_id)

    async def cancel_invoice(self, invoice_id: UUID, reason: str, company_id: UUID, user_id: UUID) -> RetailInvoice | None:
        """Cancel a bill: its stock goes back into the warehouse at the cost it
        left at, and its payments are marked cancelled (refunded)."""
        invoice = await self.get_invoice(invoice_id, company_id)
        if not invoice:
            return None
        if invoice.status == "cancelled":
            raise BusinessRulesError("CANCELLED", "This bill is already cancelled.")
        today = date.today()
        returned = await self.returned_qty_by_item(invoice.id)
        for item in invoice.items:
            left = item.quantity - returned.get(item.id, Decimal("0"))
            if left <= 0 or item.packing_item_id:
                # A line billed from a packing list: the goods are still packed —
                # its packing list goes back to "packed" (below), stock stays out.
                continue
            await self.inv.receive(ReceiveParams(
                company_id=company_id, product_id=item.product_id, variant_id=item.variant_id,
                warehouse_id=invoice.warehouse_id, quantity=left, unit_id=item.unit_id,
                unit_cost=item.unit_cost, material_type="finished_good", transaction_date=today,
                reference_type="retail_invoice_cancel", reference_id=invoice.id,
                notes=f"Cancelled retail bill {invoice.invoice_number}",
            ), user_id=user_id)
        from app.models.retail import RetailOrderAdvance, RetailPackingList
        packing_lists = (await self.db.execute(
            select(RetailPackingList).where(RetailPackingList.invoice_id == invoice.id)
        )).scalars().all()
        for pl in packing_lists:
            pl.invoice_id, pl.status = None, "packed"
        order_ids = {pl.order_id for pl in packing_lists}
        advances = {a.id: a for a in (await self.db.execute(
            select(RetailOrderAdvance).where(RetailOrderAdvance.order_id.in_(order_ids)).with_for_update()
        )).scalars().all()} if order_ids else {}
        for p in invoice.payments:
            if p.status == "active" and p.batch_ref in advances:
                # Money from an order's advance goes back to the advance, not out.
                advances[p.batch_ref].applied_amount -= p.amount
            p.status = "cancelled"
        if invoice.coupon_id:
            for r in (await self.db.execute(
                select(RetailCouponRedemption).where(RetailCouponRedemption.invoice_id == invoice.id, RetailCouponRedemption.status == "active")
            )).scalars().all():
                r.status = "reversed"
        if invoice.customer_id and (invoice.points_redeemed or invoice.points_awarded):
            customer = (await self.db.execute(
                select(RetailCustomer).where(RetailCustomer.id == invoice.customer_id).with_for_update()
            )).scalar_one()
            if invoice.points_redeemed:
                self._add_points(customer, "reversed", invoice.points_redeemed, user_id, invoice_id=invoice.id,
                                 reason=f"Points given back — {invoice.invoice_number} cancelled")
            kept = invoice.points_earned - (invoice.points_returned or 0)
            if invoice.points_awarded and kept > 0:
                self._add_points(customer, "reversed", -kept, user_id, invoice_id=invoice.id,
                                 reason=f"Points taken back — {invoice.invoice_number} cancelled")
                invoice.points_awarded = False
        invoice.status = "cancelled"
        invoice.amount_paid = Decimal("0")
        invoice.cancelled_at = datetime.now(timezone.utc)
        invoice.cancelled_by = user_id
        invoice.cancel_reason = reason.strip()
        if invoice.estimate_id:
            est = await self.db.get(RetailEstimate, invoice.estimate_id)
            if est and est.converted_invoice_id == invoice.id:
                est.status, est.converted_invoice_id = "accepted", None
        await self.db.flush()
        self.db.expire(invoice)
        return await self.get_invoice(invoice_id, company_id)

    # ── Estimates ──────────────────────────────────────────────────────────

    def _estimate_query(self):
        return select(RetailEstimate).options(selectinload(RetailEstimate.items), selectinload(RetailEstimate.customer))

    async def get_estimate(self, estimate_id: UUID, company_id: UUID) -> RetailEstimate | None:
        return (await self.db.execute(
            self._estimate_query().where(RetailEstimate.id == estimate_id, RetailEstimate.company_id == company_id)
        )).scalar_one_or_none()

    @staticmethod
    def estimate_status(e: RetailEstimate) -> str:
        if e.status in ("draft", "sent") and e.valid_until and e.valid_until < date.today():
            return "expired"
        return e.status

    async def list_estimates(
        self, company_id: UUID, search: str | None = None, status: str | None = None,
        customer_id: UUID | None = None, page: int = 1, page_size: int = 50,
    ) -> tuple[list[RetailEstimate], int]:
        q = select(RetailEstimate).where(RetailEstimate.company_id == company_id).options(selectinload(RetailEstimate.customer))
        if search:
            like = f"%{search.strip()}%"
            q = q.outerjoin(RetailCustomer, RetailCustomer.id == RetailEstimate.customer_id).where(or_(
                RetailEstimate.estimate_number.ilike(like), RetailCustomer.name.ilike(like), RetailCustomer.mobile.like(like),
            ))
        today = date.today()
        if status == "expired":
            q = q.where(RetailEstimate.status.in_(("draft", "sent")), RetailEstimate.valid_until < today)
        elif status in ("draft", "sent"):
            q = q.where(RetailEstimate.status == status,
                        or_(RetailEstimate.valid_until.is_(None), RetailEstimate.valid_until >= today))
        elif status:
            q = q.where(RetailEstimate.status == status)
        if customer_id:
            q = q.where(RetailEstimate.customer_id == customer_id)
        total = (await self.db.execute(select(func.count()).select_from(q.subquery()))).scalar() or 0
        rows = (await self.db.execute(
            q.order_by(RetailEstimate.estimate_date.desc(), RetailEstimate.estimate_number.desc())
            .offset((page - 1) * page_size).limit(page_size)
        )).scalars().all()
        return rows, total

    async def save_estimate(
        self, body: RetailEstimateCreate, company_id: UUID, user_id: UUID, can_approve: bool,
        estimate_id: UUID | None = None,
    ) -> RetailEstimate | None:
        """Create an estimate, or replace a draft/sent one's lines."""
        if body.customer_id and not await self.get_customer(body.customer_id, company_id):
            raise BusinessRulesError("NOT_FOUND", "Customer not found")
        lines, totals = await self._price(body.items, body.bill_discount_pct, company_id, user_id, can_approve)
        totals.pop("_benefits")
        for line in lines:
            line.pop("unit_id")
        settings = await self.get_settings(company_id)
        now = datetime.now(timezone.utc)
        est_date = body.estimate_date or date.today()
        valid_until = body.valid_until or est_date + timedelta(days=settings.estimate_validity_days)
        if estimate_id:
            est = await self.get_estimate(estimate_id, company_id)
            if not est:
                return None
            if est.status not in ("draft", "sent"):
                raise BusinessRulesError("LOCKED", "Only a draft or sent estimate can be changed.")
            est.items.clear()
            await self.db.flush()
            est.customer_id, est.estimate_date, est.valid_until = body.customer_id, est_date, valid_until
            est.notes, est.updated_at = body.notes, now
            for k, v in totals.items():
                setattr(est, k, v)
        else:
            est = RetailEstimate(
                company_id=company_id, customer_id=body.customer_id, estimate_date=est_date,
                valid_until=valid_until, status="draft", notes=body.notes, created_by=user_id, created_at=now,
                estimate_number=await self._next_number(RetailEstimate, RetailEstimate.estimate_number, "RE", company_id),
                **totals,
            )
            self.db.add(est)
            await self.db.flush()
        est_id = est.id
        for line in lines:
            self.db.add(RetailEstimateItem(estimate_id=est_id, **line))
        await self.db.flush()
        self.db.expire(est)
        return await self.get_estimate(est_id, company_id)

    async def set_estimate_status(self, estimate_id: UUID, status: str, company_id: UUID) -> RetailEstimate | None:
        est = await self.get_estimate(estimate_id, company_id)
        if not est:
            return None
        if est.status == "converted":
            raise BusinessRulesError("LOCKED", "This estimate has already been billed.")
        est.status = status
        est.updated_at = datetime.now(timezone.utc)
        await self.db.flush()
        return est

    async def convert_estimate(
        self, estimate_id: UUID, body: RetailEstimateConvert, company_id: UUID, user_id: UUID, can_approve: bool,
    ) -> RetailInvoice | None:
        est = await self.get_estimate(estimate_id, company_id)
        if not est:
            return None
        if est.status == "converted":
            raise BusinessRulesError("LOCKED", "This estimate has already been billed.")
        if self.estimate_status(est) == "expired":
            raise BusinessRulesError("EXPIRED", "This estimate has expired — extend its validity or make a new one.")
        if est.status == "rejected":
            raise BusinessRulesError("LOCKED", "This estimate was rejected.")
        invoice = await self.create_invoice(RetailInvoiceCreate(
            client_ref=body.client_ref, customer_id=est.customer_id, payment_mode=body.payment_mode,
            coupon_code=body.coupon_code, redeem_points=body.redeem_points,
            amount_paid_now=body.amount_paid_now, collection_mode=body.collection_mode,
            round_off=body.round_off, bill_discount_pct=est.bill_discount_pct, notes=est.notes, estimate_id=est.id,
            items=[RetailLineIn(
                product_id=i.product_id, variant_id=i.variant_id, quantity=i.quantity,
                item_discount_pct=i.item_discount_pct, unit_price=i.unit_price,
            ) for i in est.items],
        ), company_id, user_id, can_approve)
        est.status, est.converted_invoice_id = "converted", invoice.id
        est.updated_at = datetime.now(timezone.utc)
        await self.db.flush()
        return invoice
