"""ReportsService: aggregated read-only queries for all report pages."""
from datetime import date
from decimal import Decimal
from uuid import UUID

from sqlalchemy import func, select, text
from sqlalchemy.ext.asyncio import AsyncSession

from app.models.sales import Customer
from app.services.payables import DEBITED_SQL, OWED_SQL
from app.utils.dates import business_today


class ReportsService:
    def __init__(self, db: AsyncSession):
        self.db = db

    # ── Sales Summary ─────────────────────────────────────────────────────────

    async def sales_summary(
        self, company_id: UUID, from_date: date, to_date: date,
    ) -> list[dict]:
        result = await self.db.execute(
            text("""
                SELECT
                    c.legal_name            AS customer_name,
                    c.customer_type,
                    COUNT(i.id)             AS invoice_count,
                    SUM(i.taxable_amount)   AS taxable_amount,
                    SUM(i.cgst_amount)      AS cgst_amount,
                    SUM(i.sgst_amount)      AS sgst_amount,
                    SUM(i.igst_amount)      AS igst_amount,
                    SUM(i.total_amount)     AS total_amount,
                    SUM(i.paid_amount)      AS paid_amount,
                    SUM(COALESCE((SELECT SUM(COALESCE(cn.applied_amount, cn.total_amount)) FROM credit_notes cn WHERE cn.invoice_id = i.id AND cn.status <> 'cancelled'), 0)) AS credited_amount,
                    SUM(i.balance_amount)   AS outstanding
                FROM invoices i
                JOIN customers c ON c.id = i.customer_id
                WHERE i.company_id   = :cid
                  AND i.status <> 'cancelled'
                  AND i.invoice_date BETWEEN :fd AND :td
                GROUP BY c.id, c.legal_name, c.customer_type
                ORDER BY total_amount DESC
            """),
            {"cid": str(company_id), "fd": from_date, "td": to_date},
        )
        return [dict(r._mapping) for r in result]

    # ── Purchase Summary ──────────────────────────────────────────────────────

    async def purchase_summary(
        self, company_id: UUID, from_date: date, to_date: date,
    ) -> list[dict]:
        result = await self.db.execute(
            text(f"""
                SELECT
                    v.name                  AS vendor_name,
                    v.vendor_type,
                    COUNT(pe.id)            AS entry_count,
                    SUM(pe.taxable_amount)  AS taxable_amount,
                    SUM(pe.cgst_amount)     AS cgst_amount,
                    SUM(pe.sgst_amount)     AS sgst_amount,
                    SUM(pe.igst_amount)     AS igst_amount,
                    SUM(pe.total_amount)    AS total_amount,
                    SUM(COALESCE(pe.paid_amount, 0)) AS paid_amount,
                    SUM({DEBITED_SQL})      AS debited_amount,
                    -- Worked out: older GRNs never had their balance stored.
                    SUM({OWED_SQL})         AS outstanding
                FROM purchase_entries pe
                JOIN vendors v ON v.id = pe.vendor_id
                WHERE pe.company_id  = :cid
                  AND pe.status NOT IN ('draft', 'cancelled')
                  AND pe.entry_date  BETWEEN :fd AND :td
                GROUP BY v.id, v.name, v.vendor_type
                ORDER BY total_amount DESC
            """),
            {"cid": str(company_id), "fd": from_date, "td": to_date},
        )
        return [dict(r._mapping) for r in result]

    # ── Production Efficiency ─────────────────────────────────────────────────

    async def production_efficiency(
        self, company_id: UUID, from_date: date, to_date: date, status: str | None = None,
    ) -> list[dict]:
        # The lot's date is the day it was made, in IST; cancelled lots only when asked for.
        lot_day = "(pl.created_at AT TIME ZONE 'Asia/Kolkata')::date"
        clauses = ["pl.company_id = :cid", f"{lot_day} BETWEEN :fd AND :td"]
        params: dict = {"cid": str(company_id), "fd": from_date, "td": to_date}
        if status:
            clauses.append("pl.status = :status")
            params["status"] = status
        else:
            clauses.append("pl.status <> 'cancelled'")
        result = await self.db.execute(
            text(f"""
                SELECT
                    pl.id,
                    pl.lot_number,
                    COALESCE(s.name, '—')   AS style_name,
                    s.code                  AS style_code,
                    pl.planned_qty,
                    pl.actual_qty,
                    pl.status,
                    pl.delivery_date,
                    {lot_day}               AS lot_date,
                    CASE
                        WHEN pl.planned_qty > 0
                        THEN ROUND((pl.actual_qty::numeric / pl.planned_qty) * 100, 1)
                        ELSE 0
                    END                     AS efficiency_pct,
                    (pl.actual_qty - pl.planned_qty) AS variance
                FROM production_lots pl
                LEFT JOIN styles s ON s.id = pl.style_id
                WHERE {" AND ".join(clauses)}
                ORDER BY pl.created_at DESC
            """),
            params,
        )
        return [dict(r._mapping) for r in result]

    # ── GST Summary (monthly) ─────────────────────────────────────────────────

    async def gst_summary(
        self, company_id: UUID, from_date: date, to_date: date,
    ) -> dict:
        output_res = await self.db.execute(
            text("""
                SELECT
                    TO_CHAR(DATE_TRUNC('month', invoice_date), 'YYYY-MM') AS month,
                    SUM(taxable_amount)  AS taxable_amount,
                    SUM(cgst_amount)     AS cgst_amount,
                    SUM(sgst_amount)     AS sgst_amount,
                    SUM(igst_amount)     AS igst_amount,
                    SUM(total_amount)    AS total_amount,
                    COUNT(id)            AS invoice_count
                FROM invoices
                WHERE company_id   = :cid
                  AND status <> 'cancelled'
                  AND invoice_date BETWEEN :fd AND :td
                GROUP BY DATE_TRUNC('month', invoice_date)
                ORDER BY month DESC
            """),
            {"cid": str(company_id), "fd": from_date, "td": to_date},
        )
        input_res = await self.db.execute(
            text("""
                SELECT
                    TO_CHAR(DATE_TRUNC('month', entry_date), 'YYYY-MM') AS month,
                    SUM(taxable_amount)  AS taxable_amount,
                    SUM(cgst_amount)     AS cgst_amount,
                    SUM(sgst_amount)     AS sgst_amount,
                    SUM(igst_amount)     AS igst_amount,
                    SUM(total_amount)    AS total_amount,
                    COUNT(id)            AS entry_count
                FROM purchase_entries
                WHERE company_id = :cid
                  AND status NOT IN ('draft', 'cancelled')
                  AND entry_date BETWEEN :fd AND :td
                GROUP BY DATE_TRUNC('month', entry_date)
                ORDER BY month DESC
            """),
            {"cid": str(company_id), "fd": from_date, "td": to_date},
        )
        # Credit notes reduce output tax in the month they're issued (as on the GST page).
        credit_res = await self.db.execute(
            text("""
                SELECT
                    TO_CHAR(DATE_TRUNC('month', credit_note_date), 'YYYY-MM') AS month,
                    SUM(taxable_amount)  AS taxable_amount,
                    SUM(cgst_amount)     AS cgst_amount,
                    SUM(sgst_amount)     AS sgst_amount,
                    SUM(igst_amount)     AS igst_amount,
                    SUM(total_amount)    AS total_amount,
                    COUNT(id)            AS note_count
                FROM credit_notes
                WHERE company_id = :cid
                  AND status <> 'cancelled'
                  AND credit_note_date BETWEEN :fd AND :td
                GROUP BY DATE_TRUNC('month', credit_note_date)
                ORDER BY month DESC
            """),
            {"cid": str(company_id), "fd": from_date, "td": to_date},
        )
        output = [dict(r._mapping) for r in output_res]
        credit = [dict(r._mapping) for r in credit_res]
        inputs = [dict(r._mapping) for r in input_res]

        def gst(row: dict | None) -> Decimal:
            if not row:
                return Decimal("0")
            return sum((Decimal(row.get(k) or 0) for k in ("cgst_amount", "sgst_amount", "igst_amount")), Decimal("0"))

        by = lambda rows: {r["month"]: r for r in rows}  # noqa: E731
        o, cr, i = by(output), by(credit), by(inputs)
        summary = []
        for m in sorted(set(o) | set(cr) | set(i), reverse=True):
            out_tax, cn_tax, in_tax = gst(o.get(m)), gst(cr.get(m)), gst(i.get(m))
            summary.append({
                "month": m, "output_tax": out_tax, "credit_note_tax": cn_tax,
                "net_output_tax": out_tax - cn_tax, "input_tax": in_tax,
                "net_payable": out_tax - cn_tax - in_tax,
            })
        return {"summary": summary, "output": output, "credit_notes": credit, "input": inputs}

    # ── Dashboard ─────────────────────────────────────────────────────────────

    async def dashboard_money(self, company_id: UUID) -> dict:
        """Revenue this month (before GST, less credit notes), everything customers owe and
        everything owed to vendors (any date, as the ageing reports), and this year's
        revenue and purchases by month, zero-filled, in the business calendar."""
        today = business_today()
        p = {"cid": str(company_id), "ys": today.replace(month=1, day=1), "ms": today.replace(day=1), "td": today}
        rows = (await self.db.execute(text("""
            WITH m AS (
                SELECT TO_CHAR(d, 'YYYY-MM') AS month
                FROM generate_series(CAST(:ys AS date), CAST(:td AS date), interval '1 month') d
            ),
            inv AS (
                SELECT TO_CHAR(invoice_date, 'YYYY-MM') AS month, SUM(taxable_amount) AS amt
                FROM invoices WHERE company_id = :cid AND status <> 'cancelled'
                  AND invoice_date BETWEEN :ys AND :td GROUP BY 1
            ),
            cn AS (
                SELECT TO_CHAR(credit_note_date, 'YYYY-MM') AS month, SUM(taxable_amount) AS amt
                FROM credit_notes WHERE company_id = :cid AND status <> 'cancelled'
                  AND credit_note_date BETWEEN :ys AND :td GROUP BY 1
            ),
            pur AS (
                SELECT TO_CHAR(entry_date, 'YYYY-MM') AS month, SUM(taxable_amount) AS amt
                FROM purchase_entries WHERE company_id = :cid AND status NOT IN ('draft', 'cancelled')
                  AND entry_date BETWEEN :ys AND :td GROUP BY 1
            )
            SELECT m.month,
                   COALESCE(inv.amt, 0) - COALESCE(cn.amt, 0) AS revenue,
                   COALESCE(pur.amt, 0) AS purchase
            FROM m LEFT JOIN inv USING (month) LEFT JOIN cn USING (month) LEFT JOIN pur USING (month)
            ORDER BY m.month
        """), p)).mappings().all()
        monthly = [dict(r) for r in rows]
        receivable = (await self.db.execute(text("""
            SELECT COALESCE(SUM(balance_amount), 0) FROM invoices
            WHERE company_id = :cid AND status <> 'cancelled' AND balance_amount > 0
        """), p)).scalar()
        payable = (await self.db.execute(text(f"""
            SELECT COALESCE(SUM({OWED_SQL}), 0) FROM purchase_entries pe
            WHERE pe.company_id = :cid AND pe.status NOT IN ('draft', 'cancelled') AND {OWED_SQL} > 0
        """), p)).scalar()
        this_month = today.strftime("%Y-%m")
        revenue_mtd = next((r["revenue"] for r in monthly if r["month"] == this_month), Decimal("0"))
        return {"revenue_mtd": revenue_mtd, "receivable": receivable, "payable": payable, "monthly": monthly}

    async def dashboard_production(self, company_id: UUID) -> dict:
        """Lots being made (any date), the newest lots, and yarn-to-fabric runs still open."""
        p = {"cid": str(company_id)}
        by_status = {r.status: r.n for r in (await self.db.execute(text("""
            SELECT status, COUNT(*) AS n FROM production_lots
            WHERE company_id = :cid AND status IN ('cutting', 'checking', 'packing') GROUP BY status
        """), p))}
        recent = (await self.db.execute(text("""
            SELECT pl.id, pl.lot_number, pl.status, pl.planned_qty, s.name AS style_name
            FROM production_lots pl LEFT JOIN styles s ON s.id = pl.style_id
            WHERE pl.company_id = :cid AND pl.status <> 'cancelled'
            ORDER BY pl.created_at DESC LIMIT 8
        """), p)).mappings().all()
        runs = (await self.db.execute(text("""
            SELECT COUNT(*) FROM fabric_productions
            WHERE company_id = :cid AND status IN ('draft', 'in_process')
        """), p)).scalar()
        return {
            "open_lots": sum(by_status.values()),
            "cutting": by_status.get("cutting", 0),
            "in_qc_or_packing": by_status.get("checking", 0) + by_status.get("packing", 0),
            "recent_lots": [dict(r) for r in recent],
            "open_fabric_runs": runs,
        }

    async def dashboard_materials(self, company_id: UUID) -> dict:
        """Yarn and fabric lots that still have stock."""
        rows = (await self.db.execute(text("""
            SELECT l.material_type, COUNT(*) AS n
            FROM inventory_lots l
            WHERE l.company_id = :cid AND l.material_type IN ('yarn', 'fabric')
              AND (SELECT COALESCE(SUM(t.quantity * t.direction), 0) FROM inventory_transactions t
                   WHERE t.lot_id = l.id AND t.company_id = l.company_id) > 0
            GROUP BY l.material_type
        """), {"cid": str(company_id)})).all()
        got = {r.material_type: r.n for r in rows}
        return {"yarn_lots": got.get("yarn", 0), "fabric_lots": got.get("fabric", 0)}

    async def dashboard_orders_to_ship(self, company_id: UUID) -> int:
        """Sales orders confirmed, in process or part delivered."""
        return (await self.db.execute(text("""
            SELECT COUNT(*) FROM sales_orders
            WHERE company_id = :cid AND status IN ('confirmed', 'processing', 'partial')
        """), {"cid": str(company_id)})).scalar()

    # ── Stock Ageing ──────────────────────────────────────────────────────────

    async def stock_ageing(
        self, company_id: UUID, as_of: date | None = None,
        warehouse_id: UUID | None = None, bucket: str | None = None,
    ) -> list[dict]:
        """Age is computed per (product, warehouse, lot) when a transaction
        carries a lot_id, instead of only ever using the single
        earliest-ever receipt date for the whole product+warehouse — two
        batches of the same product sitting in the same warehouse now age
        independently. Transactions with no lot_id (most pre-Phase-10 data)
        fall back to the old product+warehouse grouping unchanged.
        `corrected_date` (Phase 10 manual correction) is preferred over the
        raw `transaction_date` wherever it's been set; `as_of` lets the
        caller report age as of a date other than today."""
        as_of = as_of or business_today()
        # Per SKU, warehouse and batch, valued at what the stock cost (as on the Stock page).
        result = await self.db.execute(
            text("""
                WITH stock_balance AS (
                    SELECT
                        it.product_id,
                        it.variant_id,
                        it.warehouse_id,
                        it.lot_id,
                        it.unit_id,
                        SUM(it.quantity * it.direction) AS balance,
                        SUM(it.quantity * it.direction * COALESCE(it.unit_cost, 0)) AS value
                    FROM inventory_transactions it
                    WHERE it.company_id = :cid
                      AND (CAST(:wid AS uuid) IS NULL OR it.warehouse_id = CAST(:wid AS uuid))
                    GROUP BY it.product_id, it.variant_id, it.warehouse_id, it.lot_id, it.unit_id
                    HAVING SUM(it.quantity * it.direction) > 0
                ),
                earliest_receipt AS (
                    SELECT
                        product_id,
                        variant_id,
                        warehouse_id,
                        lot_id,
                        MIN(COALESCE(corrected_date, transaction_date)) AS first_date
                    FROM inventory_transactions
                    WHERE company_id = :cid AND direction = 1
                    GROUP BY product_id, variant_id, warehouse_id, lot_id
                ),
                aged AS (
                SELECT
                    p.name              AS product_name,
                    COALESCE(pv.sku, p.code) AS sku,
                    p.product_type,
                    w.name              AS warehouse_name,
                    u.abbreviation      AS unit_symbol,
                    sb.lot_id,
                    il.lot_number       AS lot_number,
                    sb.balance,
                    ROUND(sb.value, 2)  AS stock_value,
                    er.first_date       AS oldest_receipt_date,
                    (CAST(:as_of AS DATE) - er.first_date) AS age_days,
                    CASE
                        WHEN (CAST(:as_of AS DATE) - er.first_date) <= 30  THEN '0-30 days'
                        WHEN (CAST(:as_of AS DATE) - er.first_date) <= 60  THEN '31-60 days'
                        WHEN (CAST(:as_of AS DATE) - er.first_date) <= 90  THEN '61-90 days'
                        ELSE '90+ days'
                    END                 AS age_bucket
                FROM stock_balance sb
                JOIN products   p ON p.id = sb.product_id
                JOIN warehouses w ON w.id = sb.warehouse_id
                JOIN units      u ON u.id = sb.unit_id
                LEFT JOIN product_variants pv ON pv.id = sb.variant_id
                LEFT JOIN inventory_lots il ON il.id = sb.lot_id
                LEFT JOIN earliest_receipt er
                    ON er.product_id   = sb.product_id
                    AND er.variant_id IS NOT DISTINCT FROM sb.variant_id
                    AND er.warehouse_id = sb.warehouse_id
                    AND er.lot_id IS NOT DISTINCT FROM sb.lot_id
                )
                SELECT * FROM aged
                WHERE (CAST(:bucket AS text) IS NULL OR age_bucket = CAST(:bucket AS text))
                ORDER BY age_days DESC NULLS LAST, product_name, sku
            """),
            {"cid": str(company_id), "as_of": as_of, "wid": str(warehouse_id) if warehouse_id else None,
             "bucket": bucket},
        )
        return [dict(r._mapping) for r in result]

    # ── Invoice Register & AR Ageing ──────────────────────────────────────────

    async def invoice_register(
        self, company_id: UUID, from_date: date, to_date: date,
        customer_id: UUID | None = None, status: str | None = None,
    ) -> list[dict]:
        clauses = ["i.company_id = :cid", "i.invoice_date BETWEEN :fd AND :td"]
        params: dict = {"cid": str(company_id), "fd": from_date, "td": to_date}
        if customer_id:
            clauses.append("i.customer_id = :cust")
            params["cust"] = str(customer_id)
        if status:
            clauses.append("i.status = :status")
            params["status"] = status
        else:  # cancelled invoices only when asked for
            clauses.append("i.status <> 'cancelled'")
        # Days overdue counted in the business calendar; nothing is overdue before its due date.
        params["today"] = business_today()
        result = await self.db.execute(
            text(f"""
                SELECT
                    i.id, i.invoice_number, c.legal_name AS customer_name, i.invoice_date, i.due_date,
                    i.status, i.total_amount, i.paid_amount,
                    COALESCE((SELECT SUM(COALESCE(cn.applied_amount, cn.total_amount)) FROM credit_notes cn WHERE cn.invoice_id = i.id AND cn.status <> 'cancelled'), 0) AS credited_amount,
                    CASE WHEN i.status = 'cancelled' THEN 0 ELSE i.balance_amount END AS balance_amount,
                    GREATEST(CAST(:today AS date) - COALESCE(i.due_date, i.invoice_date), 0) AS age_days,
                    CASE
                        WHEN i.status = 'cancelled' THEN 'Cancelled'
                        WHEN i.balance_amount <= 0 THEN 'Paid'
                        WHEN CAST(:today AS date) <= COALESCE(i.due_date, i.invoice_date) THEN 'Not due'
                        WHEN (CAST(:today AS date) - COALESCE(i.due_date, i.invoice_date)) <= 30 THEN '1-30 days'
                        WHEN (CAST(:today AS date) - COALESCE(i.due_date, i.invoice_date)) <= 60 THEN '31-60 days'
                        WHEN (CAST(:today AS date) - COALESCE(i.due_date, i.invoice_date)) <= 90 THEN '61-90 days'
                        ELSE '90+ days'
                    END AS age_bucket
                FROM invoices i
                JOIN customers c ON c.id = i.customer_id
                WHERE {" AND ".join(clauses)}
                ORDER BY i.invoice_date DESC
            """),
            params,
        )
        return [dict(r._mapping) for r in result]

    # ── Quotation Register ────────────────────────────────────────────────────

    async def quotation_register(
        self, company_id: UUID, from_date: date, to_date: date,
        customer_id: UUID | None = None, status: str | None = None,
    ) -> list[dict]:
        clauses = ["q.company_id = :cid", "q.quotation_date BETWEEN :fd AND :td"]
        params: dict = {"cid": str(company_id), "fd": from_date, "td": to_date}
        if customer_id:
            clauses.append("q.customer_id = :cust")
            params["cust"] = str(customer_id)
        if status:
            clauses.append("q.status = :status")
            params["status"] = status
        result = await self.db.execute(
            text(f"""
                SELECT
                    q.id, q.quotation_number, c.legal_name AS customer_name, q.quotation_date,
                    q.valid_until, q.status, q.total_amount,
                    so.id AS converted_order_id, so.order_number AS converted_order_number
                FROM quotations q
                JOIN customers c ON c.id = q.customer_id
                LEFT JOIN sales_orders so ON so.id = q.converted_order_id
                WHERE {" AND ".join(clauses)}
                ORDER BY q.quotation_date DESC
            """),
            params,
        )
        return [dict(r._mapping) for r in result]

    # ── Sales Order Book ──────────────────────────────────────────────────────

    async def sales_order_book(
        self, company_id: UUID, from_date: date, to_date: date,
        customer_id: UUID | None = None, status: str | None = None,
    ) -> list[dict]:
        clauses = ["so.company_id = :cid", "so.order_date BETWEEN :fd AND :td"]
        params: dict = {"cid": str(company_id), "fd": from_date, "td": to_date}
        if customer_id:
            clauses.append("so.customer_id = :cust")
            params["cust"] = str(customer_id)
        if status:
            clauses.append("so.status = :status")
            params["status"] = status
        else:  # cancelled orders only when asked for
            clauses.append("so.status <> 'cancelled'")
        result = await self.db.execute(
            text(f"""
                SELECT
                    so.id, so.order_number, c.legal_name AS customer_name, so.order_date,
                    so.expected_delivery, so.status, so.total_amount,
                    COALESCE(SUM(soi.quantity), 0)      AS ordered_qty,
                    COALESCE(SUM(soi.delivered_qty), 0) AS delivered_qty,
                    CASE
                        WHEN SUM(soi.quantity) > 0
                        THEN ROUND(SUM(soi.delivered_qty) / SUM(soi.quantity) * 100, 1)
                        ELSE 0
                    END AS fulfilment_pct
                FROM sales_orders so
                JOIN customers c ON c.id = so.customer_id
                LEFT JOIN sales_order_items soi ON soi.sales_order_id = so.id
                WHERE {" AND ".join(clauses)}
                GROUP BY so.id, so.order_number, c.legal_name, so.order_date,
                         so.expected_delivery, so.status, so.total_amount
                ORDER BY so.order_date DESC
            """),
            params,
        )
        return [dict(r._mapping) for r in result]

    # ── Sales by Product ──────────────────────────────────────────────────────

    async def sales_by_product(
        self, company_id: UUID, from_date: date, to_date: date,
        product_id: UUID | None = None, category_id: UUID | None = None,
    ) -> list[dict]:
        # Live orders only: drafts and cancelled orders aren't sales.
        clauses = ["so.company_id = :cid", "so.order_date BETWEEN :fd AND :td",
                   "so.status NOT IN ('draft', 'cancelled')"]
        params: dict = {"cid": str(company_id), "fd": from_date, "td": to_date}
        if product_id:
            clauses.append("soi.product_id = :pid")
            params["pid"] = str(product_id)
        if category_id:
            clauses.append("p.category_id = :catid")
            params["catid"] = str(category_id)
        result = await self.db.execute(
            text(f"""
                SELECT
                    p.name AS product_name, p.code AS product_code, cat.name AS category_name,
                    SUM(soi.quantity)      AS qty_ordered,
                    -- Revenue is before GST; GST and the total with it alongside.
                    SUM(soi.taxable_amount) AS revenue,
                    SUM(soi.taxable_amount) AS taxable_amount,
                    SUM(COALESCE(soi.cgst_amount, 0) + COALESCE(soi.sgst_amount, 0) + COALESCE(soi.igst_amount, 0)) AS gst_amount,
                    SUM(soi.total_amount)  AS total_amount,
                    COUNT(DISTINCT so.id)  AS order_count
                FROM sales_order_items soi
                JOIN sales_orders so ON so.id = soi.sales_order_id
                JOIN products p ON p.id = soi.product_id
                LEFT JOIN categories cat ON cat.id = p.category_id
                WHERE {" AND ".join(clauses)}
                GROUP BY p.id, p.name, p.code, cat.name
                ORDER BY revenue DESC
            """),
            params,
        )
        return [dict(r._mapping) for r in result]

    # ── Purchase Order Register ───────────────────────────────────────────────

    async def po_register(
        self, company_id: UUID, from_date: date, to_date: date,
        vendor_id: UUID | None = None, status: str | None = None,
    ) -> list[dict]:
        clauses = ["po.company_id = :cid", "po.order_date BETWEEN :fd AND :td"]
        params: dict = {"cid": str(company_id), "fd": from_date, "td": to_date}
        if vendor_id:
            clauses.append("po.vendor_id = :vid")
            params["vid"] = str(vendor_id)
        if status:
            clauses.append("po.status = :status")
            params["status"] = status
        else:  # cancelled POs only when asked for
            clauses.append("po.status <> 'cancelled'")
        result = await self.db.execute(
            text(f"""
                SELECT
                    po.id, po.po_number, v.name AS vendor_name, po.order_date, po.expected_date,
                    po.status, po.total_amount,
                    COALESCE(SUM(poi.ordered_qty), 0)  AS ordered_qty,
                    COALESCE(SUM(poi.received_qty), 0) AS received_qty,
                    CASE
                        WHEN SUM(poi.ordered_qty) > 0
                        THEN ROUND(SUM(poi.received_qty) / SUM(poi.ordered_qty) * 100, 1)
                        ELSE 0
                    END AS received_pct
                FROM purchase_orders po
                JOIN vendors v ON v.id = po.vendor_id
                LEFT JOIN purchase_order_items poi ON poi.purchase_order_id = po.id
                WHERE {" AND ".join(clauses)}
                GROUP BY po.id, po.po_number, v.name, po.order_date, po.expected_date,
                         po.status, po.total_amount
                ORDER BY po.order_date DESC
            """),
            params,
        )
        return [dict(r._mapping) for r in result]

    # ── GRN Register ──────────────────────────────────────────────────────────

    async def grn_register(
        self, company_id: UUID, from_date: date, to_date: date,
        vendor_id: UUID | None = None, status: str | None = None,
    ) -> list[dict]:
        clauses = ["pe.company_id = :cid", "pe.entry_date BETWEEN :fd AND :td"]
        params: dict = {"cid": str(company_id), "fd": from_date, "td": to_date}
        if vendor_id:
            clauses.append("pe.vendor_id = :vid")
            params["vid"] = str(vendor_id)
        if status:
            clauses.append("pe.status = :status")
            params["status"] = status
        else:  # cancelled GRNs only when asked for
            clauses.append("pe.status <> 'cancelled'")
        result = await self.db.execute(
            text(f"""
                SELECT
                    pe.id, pe.entry_number, v.name AS vendor_name, pe.entry_date, pe.status,
                    pe.payment_status, pe.total_amount, COALESCE(pe.paid_amount, 0) AS paid_amount,
                    {DEBITED_SQL} AS debited_amount,
                    -- A cancelled GRN owes nothing.
                    CASE WHEN pe.status = 'cancelled' THEN 0 ELSE {OWED_SQL} END AS balance_amount,
                    COALESCE(SUM(pei.received_qty), 0) AS received_qty,
                    COALESCE(SUM(pei.accepted_qty), 0) AS accepted_qty,
                    COALESCE(SUM(pei.rejected_qty), 0) AS rejected_qty
                FROM purchase_entries pe
                JOIN vendors v ON v.id = pe.vendor_id
                LEFT JOIN purchase_entry_items pei ON pei.purchase_entry_id = pe.id
                WHERE {" AND ".join(clauses)}
                GROUP BY pe.id, pe.entry_number, v.name, pe.entry_date, pe.status,
                         pe.payment_status, pe.total_amount, pe.paid_amount
                ORDER BY pe.entry_date DESC
            """),
            params,
        )
        return [dict(r._mapping) for r in result]

    # ── Vendor Payable Ageing ─────────────────────────────────────────────────

    async def vendor_payable_ageing(
        self, company_id: UUID, vendor_id: UUID | None = None,
    ) -> list[dict]:
        clauses = ["pe.company_id = :cid", "pe.status NOT IN ('draft', 'cancelled')", f"{OWED_SQL} > 0"]
        # Ages in the business's own calendar, not the database clock's (UTC).
        params: dict = {"cid": str(company_id), "today": business_today()}
        if vendor_id:
            clauses.append("pe.vendor_id = :vid")
            params["vid"] = str(vendor_id)
        result = await self.db.execute(
            text(f"""
                SELECT
                    pe.id, v.name AS vendor_name, pe.entry_number, pe.entry_date,
                    pe.total_amount, {OWED_SQL} AS balance_amount,
                    (CAST(:today AS date) - pe.entry_date) AS age_days,
                    CASE
                        WHEN (CAST(:today AS date) - pe.entry_date) <= 30 THEN '0-30 days'
                        WHEN (CAST(:today AS date) - pe.entry_date) <= 60 THEN '31-60 days'
                        WHEN (CAST(:today AS date) - pe.entry_date) <= 90 THEN '61-90 days'
                        ELSE '90+ days'
                    END AS age_bucket
                FROM purchase_entries pe
                JOIN vendors v ON v.id = pe.vendor_id
                WHERE {" AND ".join(clauses)}
                ORDER BY age_days DESC
            """),
            params,
        )
        return [dict(r._mapping) for r in result]

    # ── Stock Summary (current balance) ──────────────────────────────────────

    async def stock_summary(
        self, company_id: UUID, warehouse_id: UUID | None = None,
        category_id: UUID | None = None, product_type: str | None = None,
    ) -> list[dict]:
        clauses = ["it.company_id = :cid"]
        params: dict = {"cid": str(company_id)}
        if warehouse_id:
            clauses.append("it.warehouse_id = :wid")
            params["wid"] = str(warehouse_id)
        if category_id:
            clauses.append("p.category_id = :catid")
            params["catid"] = str(category_id)
        if product_type:
            clauses.append("p.product_type = :ptype")
            params["ptype"] = product_type
        result = await self.db.execute(
            text(f"""
                -- One row per SKU and warehouse, valued at what the stock cost
                -- (the same figures as the Stock page).
                SELECT
                    p.id AS product_id, it.variant_id,
                    p.name AS product_name, COALESCE(pv.sku, p.code) AS product_code, p.product_type,
                    cat.name AS category_name, w.name AS warehouse_name, u.abbreviation AS unit_symbol,
                    SUM(it.quantity * it.direction) AS balance,
                    ROUND(SUM(it.quantity * it.direction * COALESCE(it.unit_cost, 0)), 2) AS stock_value
                FROM inventory_transactions it
                JOIN products p   ON p.id = it.product_id
                JOIN warehouses w ON w.id = it.warehouse_id
                JOIN units u      ON u.id = it.unit_id
                LEFT JOIN product_variants pv ON pv.id = it.variant_id
                LEFT JOIN categories cat ON cat.id = p.category_id
                WHERE {" AND ".join(clauses)}
                GROUP BY p.id, p.name, p.code, p.product_type, it.variant_id, pv.sku, cat.name, w.id, w.name, u.abbreviation
                HAVING SUM(it.quantity * it.direction) <> 0
                ORDER BY p.name, pv.sku, w.name
            """),
            params,
        )
        return [dict(r._mapping) for r in result]

    # ── Material Lot Register ────────────────────────────────────────────────

    async def material_lot_register(
        self, company_id: UUID, from_date: date, to_date: date,
        material_type: str | None = None,
    ) -> list[dict]:
        # The day it was received, else the day it was entered (in IST, not UTC).
        lot_day = "COALESCE(il.received_date, (il.created_at AT TIME ZONE 'Asia/Kolkata')::date)"
        clauses = ["il.company_id = :cid", f"{lot_day} BETWEEN :fd AND :td"]
        params: dict = {"cid": str(company_id), "fd": from_date, "td": to_date}
        if material_type:
            clauses.append("il.material_type = :mtype")
            params["mtype"] = material_type
        result = await self.db.execute(
            text(f"""
                SELECT
                    il.id, il.lot_number, il.material_type, COALESCE(v.name, '—') AS supplier_name,
                    MAX(p.name) AS product_name, COALESCE(MAX(pv.sku), MAX(p.code)) AS sku,
                    il.invoice_number, il.invoice_date, il.unit_cost, {lot_day} AS lot_date,
                    COALESCE(SUM(it.quantity) FILTER (WHERE it.direction = 1), 0) AS received_qty,
                    MAX(u.abbreviation) AS unit_symbol
                FROM inventory_lots il
                LEFT JOIN vendors v ON v.id = il.supplier_id
                LEFT JOIN products p ON p.id = il.product_id
                LEFT JOIN product_variants pv ON pv.id = il.variant_id
                LEFT JOIN inventory_transactions it ON it.lot_id = il.id
                LEFT JOIN units u ON u.id = it.unit_id
                WHERE {" AND ".join(clauses)}
                GROUP BY il.id, il.lot_number, il.material_type, v.name,
                         il.invoice_number, il.invoice_date, il.unit_cost, il.created_at, il.received_date
                ORDER BY lot_date DESC, il.created_at DESC
            """),
            params,
        )
        return [dict(r._mapping) for r in result]

    # ── Lot Costing Register (reuses the exact costing engine) ──────────────
    # The one report backed by ORM + compute_lot_cost_summary() instead of raw
    # SQL — it must never recompute costing logic, only read it.

    async def lot_costing_register(
        self, company_id: UUID, from_date: date, to_date: date,
        customer_id: UUID | None = None, style_id: UUID | None = None, status: str | None = None,
    ) -> list[dict]:
        from app.models.production import ProductionLot
        from app.services.production import _LOT_FULL_LOADS, ProductionService, compute_lot_cost_summary
        from app.utils.dates import BUSINESS_TZ

        svc = ProductionService(self.db)
        # Every lot made in the period (its IST date), not just the newest 1,000.
        lot_day = func.date(func.timezone("Asia/Kolkata", ProductionLot.created_at))
        q = (select(ProductionLot)
             .where(ProductionLot.company_id == company_id, lot_day.between(from_date, to_date))
             .options(*_LOT_FULL_LOADS))
        q = q.where(ProductionLot.status == status) if status else q.where(ProductionLot.status != "cancelled")
        if customer_id:
            q = q.where(ProductionLot.customer_id == customer_id)
        if style_id:
            q = q.where(ProductionLot.style_id == style_id)
        lots = (await self.db.execute(q.order_by(ProductionLot.created_at.desc()))).scalars().all()

        customer_ids = {lot.customer_id for lot in lots if lot.customer_id}
        customer_names: dict[UUID, str] = {}
        if customer_ids:
            res = await self.db.execute(select(Customer.id, Customer.legal_name).where(Customer.id.in_(customer_ids)))
            customer_names = {r[0]: r[1] for r in res}

        rows = []
        wastage = await svc.default_wastage_pct(company_id)
        for lot in lots:
            lot_date = lot.created_at.astimezone(BUSINESS_TZ).date() if lot.created_at else None
            selling_prices = await svc.resolve_selling_prices(lot)
            s = compute_lot_cost_summary(lot, selling_prices, wastage)
            rows.append({
                "id": lot.id,
                "lot_number": lot.lot_number,
                "style_name": lot.style.name if lot.style else "—",
                "style_code": lot.style.code if lot.style else None,
                "customer_name": customer_names.get(lot.customer_id, "—") if lot.customer_id else "—",
                "status": lot.status,
                "lot_date": lot_date,
                "planned_qty": lot.planned_qty,
                "first_quality_qty": s.first_quality_qty,
                "rejected_qty": s.rejected_qty,
                "yield_pct": s.yield_pct,
                "cost_per_piece": s.cost_per_first_quality_piece,
                "selling_price_per_piece": s.actual_selling_price_per_piece,
                "profit_per_piece": s.profit_per_piece,
                "margin_pct": s.gross_margin_pct,
                "total_actual_cost": s.total_actual,
                "total_profit": s.actual_profit,
                "is_final": s.is_final,
            })
        rows.sort(key=lambda r: r["lot_date"] or date.min, reverse=True)
        return rows

    # ── Job-Work Outstanding (open vendor/worker challans) ──────────────────

    async def job_work_outstanding(
        self, company_id: UUID, vendor_id: UUID | None = None,
        worker_id: UUID | None = None, stage_type: str | None = None,
    ) -> list[dict]:
        clauses = [
            "pl.company_id = :cid",
            "c.status != 'received'",
            "(c.out_qty - COALESCE(c.in_qty, 0) - COALESCE(c.rejected_qty, 0)) > 0",
        ]
        # Ages in the business's own calendar, not the database clock's (UTC).
        params: dict = {"cid": str(company_id), "today": business_today()}
        if vendor_id:
            clauses.append("c.vendor_id = :vid")
            params["vid"] = str(vendor_id)
        if worker_id:
            clauses.append("c.worker_id = :wkid")
            params["wkid"] = str(worker_id)
        if stage_type:
            clauses.append("ps.stage_type = :stype")
            params["stype"] = stage_type
        result = await self.db.execute(
            text(f"""
                SELECT
                    c.challan_number, pl.id AS lot_id,
                    COALESCE(v.name, w.name, '—') AS assignee_name,
                    CASE WHEN c.vendor_id IS NOT NULL THEN 'vendor' ELSE 'internal_worker' END AS assignee_type,
                    pl.lot_number, ps.stage_name, ps.stage_type,
                    c.out_date, c.out_qty, c.in_date, COALESCE(c.in_qty, 0) AS in_qty,
                    COALESCE(c.rejected_qty, 0) AS rejected_qty,
                    (c.out_qty - COALESCE(c.in_qty, 0) - COALESCE(c.rejected_qty, 0)) AS pending_qty,
                    (CAST(:today AS date) - c.out_date) AS age_days,
                    c.status, c.bill_amount, c.bill_received
                FROM production_stage_challans c
                JOIN production_stages ps ON ps.id = c.production_stage_id
                JOIN production_lots pl ON pl.id = ps.production_lot_id
                LEFT JOIN vendors v ON v.id = c.vendor_id
                LEFT JOIN internal_workers w ON w.id = c.worker_id
                WHERE {" AND ".join(clauses)}
                ORDER BY c.out_date ASC
            """),
            params,
        )
        return [dict(r._mapping) for r in result]

    # ── Material Consumption ─────────────────────────────────────────────────

    async def material_consumption(
        self, company_id: UUID, from_date: date, to_date: date,
        lot_id: UUID | None = None, product_id: UUID | None = None,
    ) -> list[dict]:
        clauses = ["mi.company_id = :cid", "mi.issue_date BETWEEN :fd AND :td"]
        params: dict = {"cid": str(company_id), "fd": from_date, "td": to_date}
        if lot_id:
            clauses.append("mi.production_lot_id = :lid")
            params["lid"] = str(lot_id)
        if product_id:
            clauses.append("mii.product_id = :pid")
            params["pid"] = str(product_id)
        result = await self.db.execute(
            text(f"""
                SELECT
                    mi.id AS issue_id, pl.id AS lot_id,
                    pl.lot_number, p.name AS product_name, COALESCE(pv.sku, p.code) AS sku,
                    mi.issue_number, mi.issue_date,
                    mii.issued_qty, COALESCE(mii.returned_qty, 0) AS returned_qty,
                    COALESCE(mii.wastage_qty, 0) AS wastage_qty,
                    -- Used = issued − returned (as the lot costing counts it), at the issue's cost.
                    (mii.issued_qty - COALESCE(mii.returned_qty, 0)) AS consumed_qty,
                    u.abbreviation AS unit_symbol, mii.unit_cost,
                    ROUND((mii.issued_qty - COALESCE(mii.returned_qty, 0)) * COALESCE(mii.unit_cost, 0), 2) AS total_cost,
                    COALESCE(ps.stage_name, '—') AS stage_name
                FROM material_issue_items mii
                JOIN material_issues mi ON mi.id = mii.material_issue_id
                JOIN production_lots pl ON pl.id = mi.production_lot_id
                JOIN products p ON p.id = mii.product_id
                LEFT JOIN product_variants pv ON pv.id = mii.variant_id
                JOIN units u ON u.id = mii.unit_id
                LEFT JOIN production_stages ps ON ps.id = mi.stage_id
                WHERE {" AND ".join(clauses)}
                ORDER BY mi.issue_date DESC
            """),
            params,
        )
        return [dict(r._mapping) for r in result]

    # ── Receipt Register (customer payments) ─────────────────────────────────

    async def receipt_register(
        self, company_id: UUID, from_date: date, to_date: date,
        customer_id: UUID | None = None, payment_mode: str | None = None,
    ) -> list[dict]:
        clauses = ["p.company_id = :cid", "p.payment_date BETWEEN :fd AND :td"]
        params: dict = {"cid": str(company_id), "fd": from_date, "td": to_date}
        if customer_id:
            clauses.append("p.customer_id = :cust")
            params["cust"] = str(customer_id)
        if payment_mode:
            clauses.append("p.payment_mode = :mode")
            params["mode"] = payment_mode
        result = await self.db.execute(
            text(f"""
                SELECT
                    p.id, p.payment_number, c.legal_name AS customer_name, p.payment_date,
                    p.amount, p.payment_mode, p.reference, p.status
                FROM payments p
                JOIN customers c ON c.id = p.customer_id
                WHERE {" AND ".join(clauses)}
                ORDER BY p.payment_date DESC
            """),
            params,
        )
        return [dict(r._mapping) for r in result]

    # ── Payment Register (vendor payments) ───────────────────────────────────

    async def payment_register(
        self, company_id: UUID, from_date: date, to_date: date,
        vendor_id: UUID | None = None, payment_mode: str | None = None,
    ) -> list[dict]:
        clauses = ["p.company_id = :cid", "p.payment_date BETWEEN :fd AND :td"]
        params: dict = {"cid": str(company_id), "fd": from_date, "td": to_date}
        if vendor_id:
            clauses.append("p.vendor_id = :vid")
            params["vid"] = str(vendor_id)
        if payment_mode:
            clauses.append("p.payment_mode = :mode")
            params["mode"] = payment_mode
        result = await self.db.execute(
            text(f"""
                SELECT
                    p.id, p.payment_number, v.name AS vendor_name, p.payment_date,
                    p.amount, p.payment_mode, p.reference, p.status
                FROM vendor_payments p
                JOIN vendors v ON v.id = p.vendor_id
                WHERE {" AND ".join(clauses)}
                ORDER BY p.payment_date DESC
            """),
            params,
        )
        return [dict(r._mapping) for r in result]

    # ── Credit Note Register ─────────────────────────────────────────────────

    async def credit_note_register(
        self, company_id: UUID, from_date: date, to_date: date,
        customer_id: UUID | None = None,
    ) -> list[dict]:
        clauses = ["cn.company_id = :cid", "cn.credit_note_date BETWEEN :fd AND :td", "cn.status <> 'cancelled'"]
        params: dict = {"cid": str(company_id), "fd": from_date, "td": to_date}
        if customer_id:
            clauses.append("cn.customer_id = :cust")
            params["cust"] = str(customer_id)
        result = await self.db.execute(
            text(f"""
                SELECT
                    cn.id, cn.credit_note_number, c.legal_name AS customer_name, cn.credit_note_date,
                    cn.taxable_amount, (cn.cgst_amount + cn.sgst_amount + cn.igst_amount) AS gst_amount,
                    cn.total_amount, cn.status, cn.reason, i.id AS invoice_id, i.invoice_number
                FROM credit_notes cn
                JOIN customers c ON c.id = cn.customer_id
                LEFT JOIN invoices i ON i.id = cn.invoice_id
                WHERE {" AND ".join(clauses)}
                ORDER BY cn.credit_note_date DESC
            """),
            params,
        )
        return [dict(r._mapping) for r in result]

    # ── Debit Note Register ──────────────────────────────────────────────────

    async def debit_note_register(
        self, company_id: UUID, from_date: date, to_date: date,
        vendor_id: UUID | None = None,
    ) -> list[dict]:
        clauses = ["dn.company_id = :cid", "dn.debit_note_date BETWEEN :fd AND :td", "dn.status <> 'cancelled'"]
        params: dict = {"cid": str(company_id), "fd": from_date, "td": to_date}
        if vendor_id:
            clauses.append("dn.vendor_id = :vid")
            params["vid"] = str(vendor_id)
        result = await self.db.execute(
            text(f"""
                SELECT
                    dn.id, dn.debit_note_number, v.name AS vendor_name, dn.debit_note_date,
                    dn.total_amount, dn.status, dn.reason, pe.id AS entry_id, pe.entry_number
                FROM debit_notes dn
                JOIN vendors v ON v.id = dn.vendor_id
                LEFT JOIN purchase_entries pe ON pe.id = dn.purchase_entry_id
                WHERE {" AND ".join(clauses)}
                ORDER BY dn.debit_note_date DESC
            """),
            params,
        )
        return [dict(r._mapping) for r in result]

    # ── CRM: Lead Conversion & Ageing ─────────────────────────────────────────

    async def lead_conversion_ageing(
        self, company_id: UUID, from_date: date, to_date: date,
        pipeline_id: UUID | None = None, source_id: UUID | None = None,
    ) -> list[dict]:
        clauses = ["cl.company_id = :cid", "cl.created_at::date BETWEEN :fd AND :td"]
        params: dict = {"cid": str(company_id), "fd": from_date, "td": to_date}
        if pipeline_id:
            clauses.append("cl.pipeline_id = :pid")
            params["pid"] = str(pipeline_id)
        if source_id:
            clauses.append("cl.source_id = :sid")
            params["sid"] = str(source_id)
        result = await self.db.execute(
            text(f"""
                SELECT
                    cl.title, COALESCE(cps.name, '—') AS stage_name,
                    COALESCE(cls.name, '—') AS source_name, cl.lead_value, cl.status, cl.temperature,
                    cl.created_at::date AS created_date, cl.closed_at::date AS closed_date,
                    (CURRENT_DATE - COALESCE(
                        (SELECT MAX(h.changed_at) FROM crm_lead_stage_history h WHERE h.lead_id = cl.id)::date,
                        cl.created_at::date
                    )) AS days_in_stage
                FROM crm_leads cl
                LEFT JOIN crm_pipeline_stages cps ON cps.id = cl.stage_id
                LEFT JOIN crm_lead_sources cls ON cls.id = cl.source_id
                WHERE {" AND ".join(clauses)}
                ORDER BY cl.created_at DESC
            """),
            params,
        )
        return [dict(r._mapping) for r in result]

    # ── CRM: Employee Task Performance ───────────────────────────────────────

    async def employee_task_performance(self, company_id: UUID) -> list[dict]:
        result = await self.db.execute(
            text("""
                SELECT
                    u.full_name AS employee_name,
                    COUNT(*) FILTER (WHERE t.status = 'pending')                                   AS pending,
                    COUNT(*) FILTER (WHERE t.status = 'in_progress')                                AS in_progress,
                    COUNT(*) FILTER (WHERE t.status IN ('pending','in_progress') AND t.due_at < NOW()) AS overdue,
                    COUNT(*) FILTER (
                        WHERE t.status = 'completed' AND t.completed_at >= DATE_TRUNC('week', NOW())
                    ) AS completed_this_week
                FROM crm_tasks t
                JOIN users u ON u.id = t.assigned_to
                WHERE t.company_id = :cid
                GROUP BY u.id, u.full_name
                ORDER BY overdue DESC, pending DESC
            """),
            {"cid": str(company_id)},
        )
        return [dict(r._mapping) for r in result]

    # ── CRM: Platform-Wise Lead Analytics ────────────────────────────────────

    async def platform_lead_analytics(
        self, company_id: UUID, from_date: date, to_date: date,
        source_id: UUID | None = None, assigned_to: UUID | None = None,
        status: str | None = None, customer_id: UUID | None = None,
    ) -> list[dict]:
        clauses = ["cl.company_id = :cid", "cl.created_at::date BETWEEN :fd AND :td"]
        params: dict = {"cid": str(company_id), "fd": from_date, "td": to_date}
        if source_id:
            clauses.append("cl.source_id = :sid")
            params["sid"] = str(source_id)
        if assigned_to:
            clauses.append("cl.assigned_to = :aid")
            params["aid"] = str(assigned_to)
        if status:
            clauses.append("cl.status = :status")
            params["status"] = status
        if customer_id:
            clauses.append("cl.customer_id = :custid")
            params["custid"] = str(customer_id)
        result = await self.db.execute(
            text(f"""
                SELECT
                    COALESCE(cls.name, 'Unassigned') AS source_name,
                    COUNT(*) AS total_leads,
                    COUNT(*) FILTER (WHERE cl.temperature IN ('warm', 'hot')) AS qualified_leads,
                    COUNT(*) FILTER (WHERE cl.status = 'won') AS converted_leads,
                    COUNT(*) FILTER (WHERE cl.status = 'lost') AS lost_leads,
                    ROUND(
                        COUNT(*) FILTER (WHERE cl.status = 'won')::numeric
                        / NULLIF(COUNT(*), 0) * 100, 1
                    ) AS conversion_rate,
                    COALESCE(SUM(cl.lead_value) FILTER (WHERE cl.status = 'won'), 0) AS revenue_generated,
                    ROUND(COALESCE(AVG(cl.lead_value), 0), 2) AS avg_lead_value
                FROM crm_leads cl
                LEFT JOIN crm_lead_sources cls ON cls.id = cl.source_id
                WHERE {" AND ".join(clauses)}
                GROUP BY cls.name
                ORDER BY total_leads DESC
            """),
            params,
        )
        return [dict(r._mapping) for r in result]

    # ── CRM: Lead Acquisition Cost ───────────────────────────────────────────
    # Platform-level only — a lead can't be attributed to a specific campaign
    # (no campaign field on CrmLead), so campaign-level cost-per-lead would
    # divide a real spend by a lead count that isn't actually attributable to
    # it. Every ratio is NULL (not 0) when its denominator or spend is 0.

    async def lead_acquisition_cost(
        self, company_id: UUID, from_date: date, to_date: date,
        source_id: UUID | None = None,
    ) -> list[dict]:
        lead_clauses = ["cl.company_id = :cid", "cl.created_at::date BETWEEN :fd AND :td"]
        spend_clauses = [
            "sp.company_id = :cid",
            "sp.period_start <= :td", "sp.period_end >= :fd",
        ]
        params: dict = {"cid": str(company_id), "fd": from_date, "td": to_date}
        if source_id:
            lead_clauses.append("cl.source_id = :sid")
            spend_clauses.append("sp.source_id = :sid")
            params["sid"] = str(source_id)

        result = await self.db.execute(
            text(f"""
                WITH lead_stats AS (
                    SELECT
                        cl.source_id,
                        COUNT(*) AS total_leads,
                        COUNT(*) FILTER (WHERE cl.temperature IN ('warm', 'hot')) AS qualified_leads,
                        COUNT(*) FILTER (WHERE cl.status = 'won') AS converted_leads,
                        COALESCE(SUM(cl.lead_value) FILTER (WHERE cl.status = 'won'), 0) AS revenue_generated
                    FROM crm_leads cl
                    WHERE {" AND ".join(lead_clauses)}
                    GROUP BY cl.source_id
                ),
                spend_stats AS (
                    SELECT sp.source_id, SUM(sp.amount) AS total_ad_spend
                    FROM crm_ad_spend sp
                    WHERE {" AND ".join(spend_clauses)}
                    GROUP BY sp.source_id
                )
                SELECT
                    COALESCE(cls.name, 'Unassigned') AS source_name,
                    COALESCE(ls.total_leads, 0) AS total_leads,
                    COALESCE(ls.qualified_leads, 0) AS qualified_leads,
                    COALESCE(ls.converted_leads, 0) AS converted_leads,
                    COALESCE(ls.revenue_generated, 0) AS revenue_generated,
                    COALESCE(ss.total_ad_spend, 0) AS total_ad_spend,
                    CASE WHEN COALESCE(ss.total_ad_spend, 0) > 0 AND COALESCE(ls.total_leads, 0) > 0
                        THEN ROUND(ss.total_ad_spend / ls.total_leads, 2) END AS cost_per_lead,
                    CASE WHEN COALESCE(ss.total_ad_spend, 0) > 0 AND COALESCE(ls.qualified_leads, 0) > 0
                        THEN ROUND(ss.total_ad_spend / ls.qualified_leads, 2) END AS cost_per_qualified_lead,
                    CASE WHEN COALESCE(ss.total_ad_spend, 0) > 0 AND COALESCE(ls.converted_leads, 0) > 0
                        THEN ROUND(ss.total_ad_spend / ls.converted_leads, 2) END AS cost_per_conversion,
                    CASE WHEN COALESCE(ss.total_ad_spend, 0) > 0
                        THEN ROUND(COALESCE(ls.revenue_generated, 0) / ss.total_ad_spend, 2) END AS roas
                FROM lead_stats ls
                FULL OUTER JOIN spend_stats ss ON ss.source_id = ls.source_id
                LEFT JOIN crm_lead_sources cls ON cls.id = COALESCE(ls.source_id, ss.source_id)
                ORDER BY total_ad_spend DESC, total_leads DESC
            """),
            params,
        )
        return [dict(r._mapping) for r in result]
