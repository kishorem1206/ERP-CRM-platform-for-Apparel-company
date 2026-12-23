"""Retail Sales stage 4 — dashboard figures and the retail reports.

Every number comes from the retail tables:
- Sales are bills (active, not cancelled) on their bill date. Returns are
  counted on their return date and shown separately, so net sales =
  sales - returns.
- Collections are money received (payments, not cancelled) on their
  payment date. A collection on a credit bill is never counted as a sale.
- Hours are in India time.

A report is {title, columns: [{key, header, type}], rows, totals} so the
screen, the Excel file and the PDF all show the same thing.
"""
from datetime import date, timedelta
from decimal import Decimal
from typing import Any
from uuid import UUID

from sqlalchemy import text

from app.domain.business_rules import BusinessRulesError

TZ = "Asia/Kolkata"
ZERO = Decimal("0")

REPORTS: dict[str, dict[str, Any]] = {
    "daily_sales": {"title": "Daily Retail Sales", "description": "Sales, returns, discounts and collections for each day."},
    "monthly_sales": {"title": "Monthly Retail Sales", "description": "The same, month by month."},
    "cash_vs_credit": {"title": "Cash vs Credit Sales", "description": "How sales split between cash and credit bills."},
    "outstanding_credit": {"title": "Outstanding Credit", "description": "Every credit bill with money still owing.", "as_of": True},
    "credit_aging": {"title": "Credit Aging", "description": "What each customer owes, by how overdue it is.", "as_of": True},
    "customer_history": {"title": "Customer Purchase History", "description": "One customer's bills, returns and payments.", "needs_customer": True},
    "top_customers": {"title": "Top Customers by Spending", "description": "Customers ranked by what they spent (after returns)."},
    "frequent_customers": {"title": "Most Frequent Customers", "description": "Customers ranked by number of bills."},
    "best_products": {"title": "Best-Selling Products", "description": "Items ranked by quantity sold (after returns)."},
    "discounts": {"title": "Discount Report", "description": "Staff, coupon and points discounts, day by day."},
    "coupon_performance": {"title": "Coupon Performance", "description": "How often each coupon was used and what it gave away."},
    "loyalty_points": {"title": "Loyalty Points Report", "description": "Points earned, redeemed, expired and adjusted per customer."},
    "birthday_promotions": {"title": "Birthday Promotion Performance", "description": "Birthday coupons made and whether they were used."},
    "salesperson": {"title": "Salesperson Performance", "description": "Bills, sales and discounts by who made the bill."},
    "collections": {"title": "Credit Collection Report", "description": "Money collected against credit bills, with receipts."},
}


def _col(key: str, header: str, kind: str = "text") -> dict:
    return {"key": key, "header": header, "type": kind}


class RetailReports:
    def __init__(self, db):
        self.db = db

    async def _rows(self, sql: str, **params) -> list[dict]:
        return [dict(r) for r in (await self.db.execute(text(sql), params)).mappings().all()]

    async def _one(self, sql: str, **params) -> dict:
        return dict((await self.db.execute(text(sql), params)).mappings().one())

    # ── Dashboard ──────────────────────────────────────────────────────────

    async def dashboard(self, company_id: UUID, start: date, end: date) -> dict:
        p = {"cid": str(company_id), "f": start, "t": end}
        bills = await self._one("""
            SELECT COUNT(*) AS bills,
                   COALESCE(SUM(total_amount), 0) AS gross_sales,
                   COALESCE(SUM(gross_amount), 0) AS mrp_value,
                   COUNT(*) FILTER (WHERE payment_mode = 'cash') AS cash_bills,
                   COALESCE(SUM(total_amount) FILTER (WHERE payment_mode = 'cash'), 0) AS cash_sales,
                   COUNT(*) FILTER (WHERE payment_mode = 'credit') AS credit_bills,
                   COALESCE(SUM(total_amount) FILTER (WHERE payment_mode = 'credit'), 0) AS credit_sales,
                   COALESCE(SUM(discount_amount), 0) AS staff_discount,
                   COALESCE(SUM(coupon_discount), 0) AS coupon_discount,
                   COALESCE(SUM(points_discount), 0) AS points_discount,
                   COALESCE(SUM(points_redeemed), 0) AS points_redeemed,
                   COUNT(*) FILTER (WHERE coupon_id IS NOT NULL) AS coupon_bills,
                   COALESCE(SUM(taxable_amount), 0) AS taxable,
                   COALESCE(SUM(cgst_amount + sgst_amount), 0) AS gst
            FROM retail_invoices
            WHERE company_id = :cid AND status = 'active' AND invoice_date BETWEEN :f AND :t
        """, **p)
        items = await self._one("""
            SELECT COALESCE(SUM(it.quantity), 0) AS qty
            FROM retail_invoice_items it JOIN retail_invoices i ON i.id = it.invoice_id
            WHERE i.company_id = :cid AND i.status = 'active' AND i.invoice_date BETWEEN :f AND :t
        """, **p)
        returns = await self._one("""
            SELECT COUNT(DISTINCT r.id) AS returns, COALESCE(SUM(ri.amount), 0) AS returned_value,
                   COALESCE(SUM(ri.quantity), 0) AS returned_qty
            FROM retail_returns r JOIN retail_invoices i ON i.id = r.invoice_id
            JOIN retail_return_items ri ON ri.return_id = r.id
            WHERE r.company_id = :cid AND i.status = 'active' AND r.return_date BETWEEN :f AND :t
        """, **p)
        refunds = await self._one("""
            SELECT COALESCE(SUM(r.refund_amount), 0) AS refunds, COALESCE(SUM(r.return_amount), 0) AS return_total
            FROM retail_returns r JOIN retail_invoices i ON i.id = r.invoice_id
            WHERE r.company_id = :cid AND i.status = 'active' AND r.return_date BETWEEN :f AND :t
        """, **p)
        money = await self._one("""
            SELECT COALESCE(SUM(pm.amount) FILTER (WHERE i.payment_mode = 'cash'), 0) AS cash_collected,
                   COALESCE(SUM(pm.amount) FILTER (WHERE i.payment_mode = 'credit'), 0) AS credit_collected
            FROM retail_payments pm JOIN retail_invoices i ON i.id = pm.invoice_id
            WHERE pm.company_id = :cid AND pm.status = 'active' AND pm.payment_date BETWEEN :f AND :t
        """, **p)
        outstanding = await self._one("""
            SELECT COALESCE(SUM(total_amount - returned_amount - amount_paid + refunded_amount), 0) AS outstanding,
                   COUNT(*) AS open_bills
            FROM retail_invoices
            WHERE company_id = :cid AND status = 'active' AND payment_mode = 'credit'
              AND total_amount - returned_amount - amount_paid + refunded_amount > 0
        """, **p)
        points = await self._one(f"""
            SELECT COALESCE(SUM(points) FILTER (WHERE entry_type = 'earned'), 0) AS earned,
                   -COALESCE(SUM(points) FILTER (WHERE entry_type = 'redeemed'), 0) AS redeemed
            FROM retail_loyalty_ledger
            WHERE company_id = :cid AND (created_at AT TIME ZONE '{TZ}')::date BETWEEN :f AND :t
        """, **p)
        birthday = await self._one(f"""
            SELECT COUNT(*) AS made,
                   COUNT(*) FILTER (WHERE EXISTS (
                       SELECT 1 FROM retail_coupon_redemptions r WHERE r.coupon_id = c.id AND r.status = 'active')) AS used
            FROM retail_coupons c
            WHERE c.company_id = :cid AND c.kind = 'birthday' AND (c.created_at AT TIME ZONE '{TZ}')::date BETWEEN :f AND :t
        """, **p)
        # Order flow (today's position, not the date range): orders not yet
        # fully packed, their value still to pack, packed goods not yet
        # invoiced, and advances held (money taken, not yet a sale).
        orders = await self._one("""
            SELECT COUNT(DISTINCT o.id) AS open_orders,
                   COALESCE(SUM(oi.net_amount * GREATEST(oi.quantity - oi.packed_qty, 0) / oi.quantity), 0) AS to_pack_value
            FROM retail_orders o JOIN retail_order_items oi ON oi.order_id = o.id
            WHERE o.company_id = :cid AND o.status IN ('open', 'partial')
        """, **p)
        unbilled = await self._one("""
            SELECT COUNT(*) AS packed_not_invoiced FROM retail_packing_lists
            WHERE company_id = :cid AND status = 'packed'
        """, **p)
        advances = await self._one("""
            SELECT COALESCE(SUM(amount - applied_amount - refunded_amount), 0) AS advances_held
            FROM retail_order_advances WHERE company_id = :cid AND status = 'active'
        """, **p)
        returned_value = Decimal(refunds["return_total"])
        gross = Decimal(bills["gross_sales"])
        kpis = {
            **bills,
            "returns": returns["returns"], "returned_value": returned_value, "refunds": refunds["refunds"],
            "net_sales": gross - returned_value,
            "products_sold": Decimal(items["qty"]) - Decimal(returns["returned_qty"]),
            "average_bill": (gross / bills["bills"]).quantize(Decimal("0.01")) if bills["bills"] else ZERO,
            "total_discount": Decimal(bills["staff_discount"]) + Decimal(bills["coupon_discount"]) + Decimal(bills["points_discount"]),
            **money, "collected": Decimal(money["cash_collected"]) + Decimal(money["credit_collected"]),
            **outstanding,
            "points_earned": points["earned"], "points_redeemed_ledger": points["redeemed"],
            "birthday_coupons_made": birthday["made"], "birthday_coupons_used": birthday["used"],
            "open_orders": orders["open_orders"], "to_pack_value": Decimal(orders["to_pack_value"]).quantize(Decimal("0.01")),
            "packed_not_invoiced": unbilled["packed_not_invoiced"], "advances_held": advances["advances_held"],
        }

        hourly = await self._rows(f"""
            SELECT EXTRACT(HOUR FROM created_at AT TIME ZONE '{TZ}')::int AS hour, COUNT(*) AS bills,
                   COALESCE(SUM(total_amount), 0) AS sales
            FROM retail_invoices
            WHERE company_id = :cid AND status = 'active' AND invoice_date BETWEEN :f AND :t
            GROUP BY 1 ORDER BY 1
        """, **p)
        by_hour = {h["hour"]: h for h in hourly}
        hourly = [{"hour": h, "bills": by_hour.get(h, {}).get("bills", 0), "sales": by_hour.get(h, {}).get("sales", ZERO)} for h in range(24)]

        daily = await self.daily_rows(company_id, start, end)
        return {
            "kpis": kpis,
            "hourly": hourly,
            "daily": daily,
            "best_products": (await self.best_products(company_id, start, end, limit=10))["rows"],
            "categories": await self._rows("""
                WITH ret AS (SELECT invoice_item_id, SUM(quantity) AS qty, SUM(amount) AS amount FROM retail_return_items GROUP BY 1)
                SELECT COALESCE(c.name, 'Uncategorised') AS category,
                       SUM(it.quantity) - COALESCE(SUM(ret.qty), 0) AS qty,
                       SUM(it.net_amount) - COALESCE(SUM(ret.amount), 0) AS sales
                FROM retail_invoice_items it JOIN retail_invoices i ON i.id = it.invoice_id
                JOIN products p ON p.id = it.product_id LEFT JOIN categories c ON c.id = p.category_id
                LEFT JOIN ret ON ret.invoice_item_id = it.id
                WHERE i.company_id = :cid AND i.status = 'active' AND i.invoice_date BETWEEN :f AND :t
                GROUP BY 1 ORDER BY sales DESC LIMIT 8
            """, **p),
            "top_customers": (await self.customers_ranked(company_id, start, end, "spent", limit=10))["rows"],
            "salespeople": (await self.salesperson(company_id, start, end))["rows"],
            "coupons": (await self.coupon_performance(company_id, start, end))["rows"][:8],
        }

    async def daily_rows(self, company_id: UUID, start: date, end: date) -> list[dict]:
        if (end - start).days > 400:
            raise BusinessRulesError("RANGE_TOO_LONG", "Pick a range of at most about a year.")
        return await self._rows("""
            WITH days AS (SELECT generate_series(CAST(:f AS date), CAST(:t AS date), interval '1 day')::date AS day),
            b AS (
                SELECT invoice_date AS day, COUNT(*) AS bills, SUM(total_amount) AS sales,
                       SUM(total_amount) FILTER (WHERE payment_mode = 'cash') AS cash_sales,
                       SUM(total_amount) FILTER (WHERE payment_mode = 'credit') AS credit_sales,
                       SUM(discount_amount + coupon_discount + points_discount) AS discounts,
                       SUM(cgst_amount + sgst_amount) AS gst
                FROM retail_invoices WHERE company_id = :cid AND status = 'active' AND invoice_date BETWEEN :f AND :t
                GROUP BY 1
            ), r AS (
                SELECT r.return_date AS day, SUM(r.return_amount) AS returns
                FROM retail_returns r JOIN retail_invoices i ON i.id = r.invoice_id
                WHERE r.company_id = :cid AND i.status = 'active' AND r.return_date BETWEEN :f AND :t GROUP BY 1
            ), pm AS (
                SELECT pm.payment_date AS day,
                       SUM(pm.amount) FILTER (WHERE i.payment_mode = 'cash') AS cash_collected,
                       SUM(pm.amount) FILTER (WHERE i.payment_mode = 'credit') AS credit_collected
                FROM retail_payments pm JOIN retail_invoices i ON i.id = pm.invoice_id
                WHERE pm.company_id = :cid AND pm.status = 'active' AND pm.payment_date BETWEEN :f AND :t GROUP BY 1
            )
            SELECT d.day, COALESCE(b.bills, 0) AS bills, COALESCE(b.sales, 0) AS sales,
                   COALESCE(b.cash_sales, 0) AS cash_sales, COALESCE(b.credit_sales, 0) AS credit_sales,
                   COALESCE(r.returns, 0) AS returns, COALESCE(b.sales, 0) - COALESCE(r.returns, 0) AS net_sales,
                   COALESCE(b.discounts, 0) AS discounts, COALESCE(b.gst, 0) AS gst,
                   COALESCE(pm.cash_collected, 0) AS cash_collected, COALESCE(pm.credit_collected, 0) AS credit_collected
            FROM days d LEFT JOIN b ON b.day = d.day LEFT JOIN r ON r.day = d.day LEFT JOIN pm ON pm.day = d.day
            ORDER BY d.day
        """, cid=str(company_id), f=start, t=end)

    # ── Reports ────────────────────────────────────────────────────────────

    async def run(self, key: str, company_id: UUID, start: date, end: date, customer_id: UUID | None = None) -> dict:
        if key not in REPORTS:
            raise BusinessRulesError("NOT_FOUND", "No such report")
        if start > end:
            raise BusinessRulesError("BAD_RANGE", "The start date is after the end date.")
        fn = {
            "daily_sales": self.daily_sales, "monthly_sales": self.monthly_sales, "cash_vs_credit": self.cash_vs_credit,
            "outstanding_credit": self.outstanding_credit, "credit_aging": self.credit_aging,
            "customer_history": self.customer_history, "top_customers": self.top_customers,
            "frequent_customers": self.frequent_customers, "best_products": self.best_products,
            "discounts": self.discounts, "coupon_performance": self.coupon_performance,
            "loyalty_points": self.loyalty_points, "birthday_promotions": self.birthday_promotions,
            "salesperson": self.salesperson, "collections": self.collections,
        }[key]
        if key == "customer_history":
            if not customer_id:
                raise BusinessRulesError("CUSTOMER_REQUIRED", "Pick a customer for this report.")
            out = await fn(company_id, start, end, customer_id)
        else:
            out = await fn(company_id, start, end)
        return {"key": key, "title": REPORTS[key]["title"], **out}

    @staticmethod
    def _sum(rows: list[dict], key: str) -> Decimal:
        return sum((Decimal(r[key] or 0) for r in rows), ZERO)

    async def daily_sales(self, company_id, start, end) -> dict:
        rows = await self.daily_rows(company_id, start, end)
        return {
            "columns": [
                _col("day", "Date", "date"), _col("bills", "Bills", "int"), _col("cash_sales", "Cash sales", "money"),
                _col("credit_sales", "Credit sales", "money"), _col("sales", "Sales", "money"), _col("returns", "Returns", "money"),
                _col("net_sales", "Net sales", "money"), _col("discounts", "Discounts", "money"), _col("gst", "GST", "money"),
                _col("cash_collected", "Cash received", "money"), _col("credit_collected", "Credit collected", "money"),
            ],
            "rows": rows,
            "totals": [
                {"label": "Sales", "value": self._sum(rows, "sales"), "type": "money"},
                {"label": "Returns", "value": self._sum(rows, "returns"), "type": "money"},
                {"label": "Net sales", "value": self._sum(rows, "net_sales"), "type": "money"},
                {"label": "Credit collected", "value": self._sum(rows, "credit_collected"), "type": "money"},
            ],
        }

    async def monthly_sales(self, company_id, start, end) -> dict:
        daily = await self.daily_rows(company_id, start, end)
        months: dict[str, dict] = {}
        for d in daily:
            m = months.setdefault(d["day"].strftime("%Y-%m"), {"month": d["day"].strftime("%b %Y"), **{k: ZERO for k in (
                "bills", "cash_sales", "credit_sales", "sales", "returns", "net_sales", "discounts", "gst", "cash_collected", "credit_collected")}})
            for k in m:
                if k != "month":
                    m[k] += Decimal(d[k] or 0)
        rows = list(months.values())
        for r in rows:
            r["bills"] = int(r["bills"])
        cols = (await self.daily_sales(company_id, start, start))["columns"]
        return {"columns": [_col("month", "Month")] + cols[1:], "rows": rows,
                "totals": [{"label": "Net sales", "value": self._sum(rows, "net_sales"), "type": "money"}]}

    async def cash_vs_credit(self, company_id, start, end) -> dict:
        rows = await self._rows("""
            SELECT CASE WHEN i.payment_mode = 'cash' THEN 'Cash' ELSE 'Credit' END AS mode,
                   COUNT(*) AS bills, SUM(i.total_amount) AS sales,
                   ROUND(AVG(i.total_amount), 2) AS average_bill,
                   SUM(i.returned_amount) AS returned,
                   SUM(i.amount_paid - i.refunded_amount) AS collected,
                   SUM(CASE WHEN i.payment_mode = 'credit' THEN GREATEST(i.total_amount - i.returned_amount - i.amount_paid + i.refunded_amount, 0) ELSE 0 END) AS outstanding
            FROM retail_invoices i
            WHERE i.company_id = :cid AND i.status = 'active' AND i.invoice_date BETWEEN :f AND :t
            GROUP BY 1 ORDER BY 1
        """, cid=str(company_id), f=start, t=end)
        total = self._sum(rows, "sales")
        for r in rows:
            r["share_pct"] = (Decimal(r["sales"]) * 100 / total).quantize(Decimal("0.1")) if total else ZERO
        return {
            "columns": [_col("mode", "Payment"), _col("bills", "Bills", "int"), _col("sales", "Sales", "money"),
                        _col("share_pct", "Share %", "pct"), _col("average_bill", "Average bill", "money"),
                        _col("returned", "Returned", "money"), _col("collected", "Collected so far", "money"),
                        _col("outstanding", "Still owed", "money")],
            "rows": rows,
            "totals": [{"label": "Sales", "value": total, "type": "money"}],
        }

    async def outstanding_credit(self, company_id, start, end) -> dict:
        from app.services.retail import RetailService
        rows = await RetailService(self.db).credit_register(company_id, date.today())
        for r in rows:
            r["status"] = r["status"].replace("_", " ").title()
        return {
            "columns": [_col("invoice_number", "Bill"), _col("invoice_date", "Date", "date"), _col("customer_name", "Customer"),
                        _col("customer_mobile", "Mobile"), _col("invoice_amount", "Bill amount", "money"),
                        _col("amount_paid", "Paid", "money"), _col("outstanding", "Outstanding", "money"),
                        _col("due_date", "Due", "date"), _col("days_overdue", "Days overdue", "int"), _col("status", "Status")],
            "rows": rows,
            "totals": [{"label": "Outstanding", "value": self._sum(rows, "outstanding"), "type": "money"},
                       {"label": "Bills", "value": len(rows), "type": "int"}],
        }

    async def credit_aging(self, company_id, start, end) -> dict:
        from app.services.retail import RetailService
        rows = await RetailService(self.db).customer_aging(company_id, date.today())
        buckets = [("not_due", "Not yet due"), ("d1_30", "1–30 days"), ("d31_60", "31–60 days"), ("d61_90", "61–90 days"), ("d90_plus", "Over 90 days")]
        return {
            "columns": [_col("customer_name", "Customer"), _col("customer_mobile", "Mobile"), _col("bills", "Bills", "int"),
                        _col("outstanding", "Outstanding", "money")] + [_col(k, h, "money") for k, h in buckets]
                       + [_col("oldest_due", "Oldest due", "date")],
            "rows": rows,
            "totals": [{"label": h, "value": self._sum(rows, k), "type": "money"} for k, h in buckets],
        }

    async def customer_history(self, company_id, start, end, customer_id) -> dict:
        rows = await self._rows("""
            SELECT i.invoice_number, i.invoice_date,
                   CASE WHEN i.payment_mode = 'cash' THEN 'Cash' ELSE 'Credit' END AS mode,
                   (SELECT SUM(quantity) FROM retail_invoice_items WHERE invoice_id = i.id) AS items,
                   i.total_amount, i.returned_amount, i.amount_paid - i.refunded_amount AS paid,
                   CASE WHEN i.status = 'active' THEN GREATEST(i.total_amount - i.returned_amount - i.amount_paid + i.refunded_amount, 0) ELSE 0 END AS outstanding,
                   i.discount_amount + i.coupon_discount + i.points_discount AS discounts,
                   i.points_earned - i.points_returned AS points_earned, i.points_redeemed,
                   CASE WHEN i.status = 'cancelled' THEN 'Cancelled' ELSE INITCAP(REPLACE(i.payment_status, '_', ' ')) END AS status
            FROM retail_invoices i
            WHERE i.company_id = :cid AND i.customer_id = :cust AND i.invoice_date BETWEEN :f AND :t
            ORDER BY i.invoice_date DESC, i.invoice_number DESC
        """, cid=str(company_id), cust=str(customer_id), f=start, t=end)
        active = [r for r in rows if r["status"] != "Cancelled"]
        return {
            "columns": [_col("invoice_number", "Bill"), _col("invoice_date", "Date", "date"), _col("mode", "Payment"),
                        _col("items", "Items", "qty"), _col("total_amount", "Total", "money"), _col("returned_amount", "Returned", "money"),
                        _col("paid", "Paid", "money"), _col("outstanding", "Outstanding", "money"), _col("discounts", "Discounts", "money"),
                        _col("points_earned", "Points earned", "int"), _col("points_redeemed", "Points used", "int"), _col("status", "Status")],
            "rows": rows,
            "totals": [{"label": "Spent (after returns)", "value": self._sum(active, "total_amount") - self._sum(active, "returned_amount"), "type": "money"},
                       {"label": "Bills", "value": len(active), "type": "int"},
                       {"label": "Outstanding", "value": self._sum(active, "outstanding"), "type": "money"}],
        }

    async def customers_ranked(self, company_id, start, end, order: str, limit: int | None = None) -> dict:
        order_by = "spent DESC, bills DESC" if order == "spent" else "bills DESC, spent DESC"
        rows = await self._rows(f"""
            SELECT c.id AS customer_id, c.name AS customer_name, c.mobile AS customer_mobile, c.city,
                   COUNT(i.id) AS bills, SUM(i.total_amount - i.returned_amount) AS spent,
                   ROUND(SUM(i.total_amount - i.returned_amount) / NULLIF(COUNT(i.id), 0), 2) AS average_bill,
                   MAX(i.invoice_date) AS last_purchase, c.loyalty_points
            FROM retail_invoices i JOIN retail_customers c ON c.id = i.customer_id
            WHERE i.company_id = :cid AND i.status = 'active' AND i.invoice_date BETWEEN :f AND :t
            GROUP BY c.id ORDER BY {order_by} {"LIMIT " + str(int(limit)) if limit else ""}
        """, cid=str(company_id), f=start, t=end)
        return {
            "columns": [_col("customer_name", "Customer"), _col("customer_mobile", "Mobile"), _col("city", "City"),
                        _col("bills", "Bills", "int"), _col("spent", "Spent", "money"), _col("average_bill", "Average bill", "money"),
                        _col("last_purchase", "Last purchase", "date"), _col("loyalty_points", "Points", "int")],
            "rows": rows,
            "totals": [{"label": "Customers", "value": len(rows), "type": "int"},
                       {"label": "Spent", "value": self._sum(rows, "spent"), "type": "money"}],
        }

    async def top_customers(self, company_id, start, end) -> dict:
        return await self.customers_ranked(company_id, start, end, "spent")

    async def frequent_customers(self, company_id, start, end) -> dict:
        return await self.customers_ranked(company_id, start, end, "bills")

    async def best_products(self, company_id, start, end, limit: int | None = None) -> dict:
        rows = await self._rows(f"""
            WITH ret AS (
                SELECT ri.invoice_item_id, SUM(ri.quantity) AS qty, SUM(ri.amount) AS amount
                FROM retail_return_items ri GROUP BY 1
            )
            SELECT it.product_id, MIN(p.name) AS product, MIN(c.name) AS category,
                   SUM(it.quantity) AS qty_sold, COALESCE(SUM(ret.qty), 0) AS qty_returned,
                   SUM(it.quantity) - COALESCE(SUM(ret.qty), 0) AS net_qty,
                   SUM(it.net_amount) - COALESCE(SUM(ret.amount), 0) AS net_sales,
                   COUNT(DISTINCT i.id) AS bills
            FROM retail_invoice_items it JOIN retail_invoices i ON i.id = it.invoice_id
            JOIN products p ON p.id = it.product_id LEFT JOIN categories c ON c.id = p.category_id
            LEFT JOIN ret ON ret.invoice_item_id = it.id
            WHERE i.company_id = :cid AND i.status = 'active' AND i.invoice_date BETWEEN :f AND :t
            GROUP BY it.product_id ORDER BY net_qty DESC, net_sales DESC {"LIMIT " + str(int(limit)) if limit else ""}
        """, cid=str(company_id), f=start, t=end)
        total = self._sum(rows, "net_sales")
        for r in rows:
            r["share_pct"] = (Decimal(r["net_sales"]) * 100 / total).quantize(Decimal("0.1")) if total else ZERO
        return {
            "columns": [_col("product", "Product"), _col("category", "Category"), _col("bills", "Bills", "int"),
                        _col("qty_sold", "Sold", "qty"), _col("qty_returned", "Returned", "qty"), _col("net_qty", "Net qty", "qty"),
                        _col("net_sales", "Net sales", "money"), _col("share_pct", "Share %", "pct")],
            "rows": rows,
            "totals": [{"label": "Items sold (net)", "value": self._sum(rows, "net_qty"), "type": "qty"},
                       {"label": "Net sales", "value": total, "type": "money"}],
        }

    async def discounts(self, company_id, start, end) -> dict:
        rows = await self._rows("""
            SELECT invoice_date AS day, COUNT(*) AS bills, SUM(gross_amount) AS mrp_value,
                   SUM(discount_amount) AS staff_discount, SUM(coupon_discount) AS coupon_discount,
                   SUM(points_discount) AS points_discount,
                   SUM(discount_amount + coupon_discount + points_discount) AS total_discount,
                   COUNT(*) FILTER (WHERE discount_approved_by IS NOT NULL) AS approved_over_max
            FROM retail_invoices
            WHERE company_id = :cid AND status = 'active' AND invoice_date BETWEEN :f AND :t
            GROUP BY 1 ORDER BY 1
        """, cid=str(company_id), f=start, t=end)
        for r in rows:
            r["discount_pct"] = (Decimal(r["total_discount"]) * 100 / Decimal(r["mrp_value"])).quantize(Decimal("0.1")) if r["mrp_value"] else ZERO
        mrp = self._sum(rows, "mrp_value")
        total = self._sum(rows, "total_discount")
        return {
            "columns": [_col("day", "Date", "date"), _col("bills", "Bills", "int"), _col("mrp_value", "Sub total", "money"),
                        _col("staff_discount", "Staff discount", "money"), _col("coupon_discount", "Coupons", "money"),
                        _col("points_discount", "Points", "money"), _col("total_discount", "Total discount", "money"),
                        _col("discount_pct", "% of sub total", "pct"), _col("approved_over_max", "Approved above max", "int")],
            "rows": rows,
            "totals": [{"label": "Total discount", "value": total, "type": "money"},
                       {"label": "% of sub total", "value": (total * 100 / mrp).quantize(Decimal("0.1")) if mrp else ZERO, "type": "pct"},
                       {"label": "Bills above max", "value": sum(r["approved_over_max"] for r in rows), "type": "int"}],
        }

    async def coupon_performance(self, company_id, start, end) -> dict:
        rows = await self._rows("""
            SELECT c.code, c.name, INITCAP(c.kind) AS kind,
                   CASE WHEN c.discount_type = 'percent' THEN c.discount_value || '%' ELSE '₹' || c.discount_value END AS offer,
                   COUNT(r.id) FILTER (WHERE i.invoice_date BETWEEN :f AND :t) AS uses,
                   COALESCE(SUM(r.discount_amount) FILTER (WHERE i.invoice_date BETWEEN :f AND :t), 0) AS discount_given,
                   COALESCE(SUM(i.total_amount) FILTER (WHERE i.invoice_date BETWEEN :f AND :t), 0) AS sales_with_coupon,
                   c.max_uses
            FROM retail_coupons c
            LEFT JOIN retail_coupon_redemptions r ON r.coupon_id = c.id AND r.status = 'active'
            LEFT JOIN retail_invoices i ON i.id = r.invoice_id
            WHERE c.company_id = :cid
            GROUP BY c.id ORDER BY uses DESC, discount_given DESC
        """, cid=str(company_id), f=start, t=end)
        rows = [r for r in rows if r["uses"] or r["kind"] != "Birthday"]
        for r in rows:
            r["average_bill"] = (Decimal(r["sales_with_coupon"]) / r["uses"]).quantize(Decimal("0.01")) if r["uses"] else None
        return {
            "columns": [_col("code", "Coupon"), _col("name", "Name"), _col("kind", "Type"), _col("offer", "Offer"),
                        _col("uses", "Uses", "int"), _col("max_uses", "Max uses", "int"), _col("discount_given", "Discount given", "money"),
                        _col("sales_with_coupon", "Bills total", "money"), _col("average_bill", "Average bill", "money")],
            "rows": rows,
            "totals": [{"label": "Uses", "value": sum(r["uses"] for r in rows), "type": "int"},
                       {"label": "Discount given", "value": self._sum(rows, "discount_given"), "type": "money"}],
        }

    async def loyalty_points(self, company_id, start, end) -> dict:
        rows = await self._rows(f"""
            SELECT c.name AS customer_name, c.mobile AS customer_mobile,
                   COALESCE(SUM(l.points) FILTER (WHERE l.entry_type = 'earned'), 0) AS earned,
                   -COALESCE(SUM(l.points) FILTER (WHERE l.entry_type = 'redeemed'), 0) AS redeemed,
                   -COALESCE(SUM(l.points) FILTER (WHERE l.entry_type = 'expired'), 0) AS expired,
                   COALESCE(SUM(l.points) FILTER (WHERE l.entry_type IN ('adjusted', 'reversed')), 0) AS adjusted,
                   c.loyalty_points AS balance
            FROM retail_loyalty_ledger l JOIN retail_customers c ON c.id = l.customer_id
            WHERE l.company_id = :cid AND (l.created_at AT TIME ZONE '{TZ}')::date BETWEEN :f AND :t
            GROUP BY c.id ORDER BY earned DESC
        """, cid=str(company_id), f=start, t=end)
        value = await self._one("SELECT COALESCE(point_value, 1) AS v FROM retail_settings WHERE company_id = :cid", cid=str(company_id))
        outstanding = await self._one("SELECT COALESCE(SUM(loyalty_points), 0) AS p FROM retail_customers WHERE company_id = :cid", cid=str(company_id))
        return {
            "columns": [_col("customer_name", "Customer"), _col("customer_mobile", "Mobile"), _col("earned", "Earned", "int"),
                        _col("redeemed", "Redeemed", "int"), _col("expired", "Expired", "int"),
                        _col("adjusted", "Adjusted / reversed", "int"), _col("balance", "Balance now", "int")],
            "rows": rows,
            "totals": [{"label": "Earned", "value": sum(r["earned"] for r in rows), "type": "int"},
                       {"label": "Redeemed", "value": sum(r["redeemed"] for r in rows), "type": "int"},
                       {"label": "Points outstanding (all customers)", "value": outstanding["p"], "type": "int"},
                       {"label": "Liability", "value": Decimal(outstanding["p"]) * Decimal(value["v"]), "type": "money"}],
        }

    async def birthday_promotions(self, company_id, start, end) -> dict:
        rows = await self._rows(f"""
            SELECT cu.name AS customer_name, cu.mobile AS customer_mobile, cu.date_of_birth, c.code,
                   c.start_date, c.expiry_date, i.invoice_number, i.invoice_date AS used_on,
                   COALESCE(r.discount_amount, 0) AS discount_given, COALESCE(i.total_amount, 0) AS bill_total,
                   CASE WHEN r.id IS NOT NULL THEN 'Used' WHEN c.expiry_date < CURRENT_DATE THEN 'Expired' ELSE 'Open' END AS status
            FROM retail_coupons c JOIN retail_customers cu ON cu.id = c.customer_id
            LEFT JOIN retail_coupon_redemptions r ON r.coupon_id = c.id AND r.status = 'active'
            LEFT JOIN retail_invoices i ON i.id = r.invoice_id
            WHERE c.company_id = :cid AND c.kind = 'birthday' AND (c.created_at AT TIME ZONE '{TZ}')::date BETWEEN :f AND :t
            ORDER BY c.start_date
        """, cid=str(company_id), f=start, t=end)
        used = sum(1 for r in rows if r["status"] == "Used")
        return {
            "columns": [_col("customer_name", "Customer"), _col("customer_mobile", "Mobile"), _col("date_of_birth", "Birthday", "date"),
                        _col("code", "Coupon"), _col("start_date", "Valid from", "date"), _col("expiry_date", "Valid to", "date"),
                        _col("status", "Status"), _col("invoice_number", "Used on bill"), _col("discount_given", "Discount", "money"),
                        _col("bill_total", "Bill total", "money")],
            "rows": rows,
            "totals": [{"label": "Coupons made", "value": len(rows), "type": "int"},
                       {"label": "Used", "value": used, "type": "int"},
                       {"label": "Redemption %", "value": (Decimal(used) * 100 / len(rows)).quantize(Decimal("0.1")) if rows else ZERO, "type": "pct"},
                       {"label": "Sales from birthday coupons", "value": self._sum(rows, "bill_total"), "type": "money"}],
        }

    async def salesperson(self, company_id, start, end) -> dict:
        rows = await self._rows("""
            SELECT COALESCE(u.full_name, u.email, 'Unknown') AS salesperson,
                   COUNT(i.id) AS bills, SUM(i.total_amount) AS sales, SUM(i.returned_amount) AS returned,
                   ROUND(SUM(i.total_amount) / NULLIF(COUNT(i.id), 0), 2) AS average_bill,
                   SUM((SELECT SUM(quantity) FROM retail_invoice_items WHERE invoice_id = i.id)) AS items,
                   SUM(i.discount_amount + i.coupon_discount + i.points_discount) AS discounts,
                   COUNT(*) FILTER (WHERE i.discount_approved_by IS NOT NULL) AS approved_over_max,
                   COUNT(*) FILTER (WHERE i.payment_mode = 'credit') AS credit_bills
            FROM retail_invoices i LEFT JOIN users u ON u.id = i.created_by
            WHERE i.company_id = :cid AND i.status = 'active' AND i.invoice_date BETWEEN :f AND :t
            GROUP BY 1 ORDER BY sales DESC
        """, cid=str(company_id), f=start, t=end)
        return {
            "columns": [_col("salesperson", "Salesperson"), _col("bills", "Bills", "int"), _col("sales", "Sales", "money"),
                        _col("returned", "Returned", "money"), _col("average_bill", "Average bill", "money"), _col("items", "Items", "qty"),
                        _col("discounts", "Discounts", "money"), _col("approved_over_max", "Above max", "int"),
                        _col("credit_bills", "Credit bills", "int")],
            "rows": rows,
            "totals": [{"label": "Sales", "value": self._sum(rows, "sales"), "type": "money"}],
        }

    async def collections(self, company_id, start, end) -> dict:
        rows = await self._rows("""
            SELECT pm.receipt_number, pm.payment_date, c.name AS customer_name, c.mobile AS customer_mobile,
                   i.invoice_number, CASE WHEN pm.mode = 'upi' THEN 'UPI' ELSE INITCAP(pm.mode) END AS mode, pm.reference, pm.amount,
                   CASE WHEN pm.status = 'active' THEN 'Received' ELSE 'Cancelled' END AS status, pm.cancel_reason
            FROM retail_payments pm JOIN retail_invoices i ON i.id = pm.invoice_id
            LEFT JOIN retail_customers c ON c.id = i.customer_id
            WHERE pm.company_id = :cid AND i.payment_mode = 'credit' AND pm.payment_date BETWEEN :f AND :t
            ORDER BY pm.payment_date, pm.receipt_number
        """, cid=str(company_id), f=start, t=end)
        received = [r for r in rows if r["status"] == "Received"]
        by_mode: dict[str, Decimal] = {}
        for r in received:
            by_mode[r["mode"]] = by_mode.get(r["mode"], ZERO) + Decimal(r["amount"])
        return {
            "columns": [_col("receipt_number", "Receipt"), _col("payment_date", "Date", "date"), _col("customer_name", "Customer"),
                        _col("customer_mobile", "Mobile"), _col("invoice_number", "Bill"), _col("mode", "Mode"),
                        _col("reference", "Reference"), _col("amount", "Amount", "money"), _col("status", "Status"),
                        _col("cancel_reason", "Cancel reason")],
            "rows": rows,
            "totals": [{"label": "Collected", "value": self._sum(received, "amount"), "type": "money"}]
                      + [{"label": m, "value": v, "type": "money"} for m, v in sorted(by_mode.items())],
        }


# ── Export ────────────────────────────────────────────────────────────────────

def fmt_value(value, kind: str) -> str:
    if value is None or value == "":
        return ""
    if kind == "money":
        return f"₹{Decimal(value):,.2f}"
    if kind == "pct":
        return f"{Decimal(value):.1f}%"
    if kind == "qty":
        return f"{Decimal(value).normalize():f}"
    if kind == "date" and hasattr(value, "strftime"):
        return value.strftime("%d %b %Y")
    return str(value)


def to_xlsx(report: dict, subtitle: str) -> bytes:
    from io import BytesIO
    from openpyxl import Workbook
    from openpyxl.styles import Alignment, Font, PatternFill
    from openpyxl.utils import get_column_letter

    wb = Workbook()
    ws = wb.active
    ws.title = report["title"][:31]
    ws.append([report["title"]])
    ws["A1"].font = Font(bold=True, size=14, color="0049A7")
    ws.append([subtitle])
    for t in report.get("totals", []):
        ws.append([t["label"], float(t["value"]) if t["type"] in ("money", "pct", "qty") else t["value"]])
    ws.append([])
    header_row = ws.max_row + 1
    ws.append([c["header"] for c in report["columns"]])
    for cell in ws[header_row]:
        cell.font = Font(bold=True, color="FFFFFF")
        cell.fill = PatternFill("solid", fgColor="0049A7")
        cell.alignment = Alignment(horizontal="center")
    for row in report["rows"]:
        out = []
        for c in report["columns"]:
            v = row.get(c["key"])
            if v is not None and c["type"] in ("money", "pct", "qty"):
                v = float(v)
            elif v is not None and c["type"] not in ("int", "date"):
                v = str(v)
            out.append(v)
        ws.append(out)
    for i, c in enumerate(report["columns"], start=1):
        letter = get_column_letter(i)
        ws.column_dimensions[letter].width = max(12, min(40, len(c["header"]) + 4))
        fmt = {"money": "#,##0.00", "pct": "0.0", "qty": "#,##0.###", "date": "dd-mmm-yyyy"}.get(c["type"])
        if fmt:
            for cell in ws[letter][header_row:]:
                cell.number_format = fmt
    ws.freeze_panes = ws.cell(row=header_row + 1, column=1)
    buf = BytesIO()
    wb.save(buf)
    return buf.getvalue()


def to_pdf(report: dict, subtitle: str, company_name: str | None) -> bytes:
    from app.services.report_export import render_report_table_pdf
    columns = [{"key": c["key"], "header": c["header"]} for c in report["columns"]]
    rows = [{c["key"]: fmt_value(r.get(c["key"]), c["type"]) for c in report["columns"]} for r in report["rows"]]
    totals = [{"label": t["label"], "value": fmt_value(t["value"], t["type"])} for t in report.get("totals", [])]
    return render_report_table_pdf(company_name, report["title"], subtitle, columns, rows, totals)


def default_range(start: date | None, end: date | None) -> tuple[date, date]:
    end = end or date.today()
    start = start or (end - timedelta(days=29))
    return start, end
