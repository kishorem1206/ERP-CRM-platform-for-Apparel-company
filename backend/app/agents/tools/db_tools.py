"""Database-backed query functions for ERP agent tools.

Every figure follows the same rules as the reports: cancelled documents are left out, revenue is
before GST less credit notes, what's owed is the open balance (invoices) or total − paid − debit
notes (GRNs). Each tool needs the permission its page needs (TOOL_PERMISSIONS) and runs through
`run_tool`, which checks it and keeps a failing query from breaking the chat.
"""
import json
import logging
from collections.abc import Awaitable, Callable

from sqlalchemy import text
from sqlalchemy.ext.asyncio import AsyncSession

from app.services.payables import OWED_SQL
from app.utils.dates import business_today
from app.utils.search import like_contains

log = logging.getLogger(__name__)

# Any one of these lets a user call the tool (the same rights as the page holding that data).
TOOL_PERMISSIONS: dict[str, tuple[str, ...]] = {
    "get_stock_balance": ("inventory.view",),
    "get_recent_transactions": ("inventory.view",),
    "get_sales_orders": ("sales.view",),
    "get_outstanding_invoices": ("finance.view", "sales.view"),
    "get_customer_outstanding": ("finance.view", "sales.view"),
    "get_revenue_summary": ("finance.view", "reports.view"),
    "get_vendor_outstanding": ("finance.view", "purchase.view"),
    "get_purchase_orders": ("purchase.view",),
    "get_production_lots": ("production.view",),
}

ACCESS_NOTE = (
    "If a tool returns an error saying the user doesn't have access, tell the user plainly that their role "
    "doesn't include that information. Never guess or fill in the figures."
)


def limit_of(args: dict, default: int = 10, most: int = 20) -> int:
    """The model's `limit`, as a whole number from 1 to `most`."""
    try:
        n = int(args.get("limit", default))
    except (TypeError, ValueError):
        n = default
    return max(1, min(n, most))


async def run_tool(
    db: AsyncSession, permissions: list[str], name: str,
    fetch: Callable[[], Awaitable[list[dict]]] | None, empty: str,
) -> str:
    """Run one tool for the model: refuse it without the permission, and turn a failure into
    an error message (in a savepoint, so the rest of the chat's queries still work)."""
    needed = TOOL_PERMISSIONS.get(name)
    if needed is None or fetch is None:
        return json.dumps({"error": f"Unknown tool: {name}"})
    if not any(p in permissions for p in needed):
        return json.dumps({"error": "The user doesn't have access to this information."})
    try:
        async with db.begin_nested():
            data = await fetch()
    except Exception:  # noqa: BLE001 — reported to the model, logged for us
        log.exception("AI tool %s failed", name)
        return json.dumps({"error": "This information couldn't be read right now."})
    return to_json(data) if data else empty


def _name_filter(column: str, value: str | None, params: dict, key: str) -> str:
    if not value or not value.strip():
        return ""
    params[key] = like_contains(value.strip())
    return f"AND {column} ILIKE :{key} ESCAPE '\\'"


async def query_stock_balance(
    db: AsyncSession, company_id: str, product_name: str | None = None
) -> list[dict]:
    params: dict = {"cid": company_id}
    extra = _name_filter("p.name", product_name, params, "pname")
    sql = f"""
    SELECT
        p.name                       AS product_name,
        COALESCE(v.sku, p.code)      AS sku,
        p.product_type,
        w.name                       AS warehouse_name,
        u.abbreviation               AS unit,
        SUM(t.quantity * t.direction) AS quantity
    FROM inventory_transactions t
    JOIN products  p ON p.id = t.product_id
    LEFT JOIN product_variants v ON v.id = t.variant_id
    JOIN warehouses w ON w.id = t.warehouse_id
    JOIN units      u ON u.id = t.unit_id
    WHERE t.company_id = :cid {extra}
    GROUP BY p.name, COALESCE(v.sku, p.code), p.product_type, w.name, u.abbreviation
    HAVING SUM(t.quantity * t.direction) > 0
    ORDER BY p.name, sku, w.name
    LIMIT 100
    """
    result = await db.execute(text(sql), params)
    return [dict(r) for r in result.mappings().all()]


async def query_recent_transactions(
    db: AsyncSession, company_id: str,
    product_name: str | None = None, limit: int = 10
) -> list[dict]:
    params: dict = {"cid": company_id, "limit": limit}
    extra = _name_filter("p.name", product_name, params, "pname")
    sql = f"""
    SELECT
        t.transaction_date::text      AS transaction_date,
        t.transaction_type,
        CASE WHEN t.direction = 1 THEN 'IN' ELSE 'OUT' END AS direction,
        t.quantity::float             AS quantity,
        p.name                        AS product_name,
        COALESCE(v.sku, p.code)       AS sku,
        w.name                        AS warehouse_name,
        u.abbreviation                AS unit,
        t.reference_type
    FROM inventory_transactions t
    JOIN products  p ON p.id = t.product_id
    LEFT JOIN product_variants v ON v.id = t.variant_id
    JOIN warehouses w ON w.id = t.warehouse_id
    JOIN units      u ON u.id = t.unit_id
    WHERE t.company_id = :cid {extra}
    ORDER BY t.transaction_date DESC, t.created_at DESC
    LIMIT :limit
    """
    result = await db.execute(text(sql), params)
    return [dict(r) for r in result.mappings().all()]


async def query_sales_orders(
    db: AsyncSession, company_id: str,
    status: str | None = None, customer_name: str | None = None, limit: int = 10
) -> list[dict]:
    params: dict = {"cid": company_id, "limit": limit}
    extra = _name_filter("c.legal_name", customer_name, params, "cname")
    if status:
        extra += " AND so.status = :status"
        params["status"] = status.strip().lower()
    sql = f"""
    SELECT
        so.order_number,
        so.order_date::text           AS order_date,
        so.status,
        so.expected_delivery::text    AS expected_delivery,
        c.legal_name                  AS customer_name,
        so.taxable_amount::float      AS amount_before_gst,
        so.total_amount::float        AS total_amount
    FROM sales_orders so
    JOIN customers c ON c.id = so.customer_id
    WHERE so.company_id = :cid {extra}
    ORDER BY so.order_date DESC, so.created_at DESC
    LIMIT :limit
    """
    result = await db.execute(text(sql), params)
    return [dict(r) for r in result.mappings().all()]


async def query_outstanding_invoices(
    db: AsyncSession, company_id: str, customer_name: str | None = None
) -> list[dict]:
    """Invoices with something still owed (after payments and credit notes), oldest due first."""
    params: dict = {"cid": company_id, "today": business_today()}
    extra = _name_filter("c.legal_name", customer_name, params, "cname")
    sql = f"""
    SELECT
        inv.invoice_number,
        inv.invoice_date::text        AS invoice_date,
        inv.due_date::text            AS due_date,
        c.legal_name                  AS customer_name,
        inv.total_amount::float       AS invoice_total,
        inv.balance_amount::float     AS balance_owed,
        GREATEST(CAST(:today AS date) - inv.due_date, 0) AS days_overdue,
        inv.status
    FROM invoices inv
    JOIN customers c ON c.id = inv.customer_id
    WHERE inv.company_id = :cid
      AND inv.status <> 'cancelled'
      AND inv.balance_amount > 0
      {extra}
    ORDER BY inv.due_date ASC NULLS LAST
    LIMIT 100
    """
    result = await db.execute(text(sql), params)
    return [dict(r) for r in result.mappings().all()]


async def query_revenue_summary(
    db: AsyncSession, company_id: str, period: str | None = None
) -> list[dict]:
    """Revenue = invoices before GST less credit notes (cancelled ones left out), in total,
    by month (last 12) or by customer (top 20). GST and the invoiced total are shown beside it."""
    params: dict = {"cid": company_id}
    if period == "month":
        key, join, group, order, lim = ("TO_CHAR(d, 'YYYY-MM')", "", "1", "1 DESC", 12)
        select_key = "month"
    elif period == "customer":
        key, join, group, order, lim = ("c.legal_name", "JOIN customers c ON c.id = x.customer_id", "1", "net_revenue DESC", 20)
        select_key = "customer_name"
    else:
        key, join, group, order, lim = ("'all'", "", "1", "1", 1)
        select_key = "period"
    sql = f"""
    WITH x AS (
        SELECT invoice_date AS d, customer_id, taxable_amount AS taxable,
               cgst_amount + sgst_amount + igst_amount AS gst, total_amount AS total, 0 AS credited, 1 AS n
        FROM invoices WHERE company_id = :cid AND status <> 'cancelled'
        UNION ALL
        SELECT credit_note_date, customer_id, 0, 0, 0, taxable_amount, 0
        FROM credit_notes WHERE company_id = :cid AND status <> 'cancelled'
    )
    SELECT
        {key}                          AS {select_key},
        SUM(x.n)                       AS invoice_count,
        SUM(x.taxable)::float          AS invoiced_before_gst,
        SUM(x.credited)::float         AS credit_notes_before_gst,
        (SUM(x.taxable) - SUM(x.credited))::float AS net_revenue,
        SUM(x.gst)::float              AS gst_on_invoices,
        SUM(x.total)::float            AS invoiced_with_gst,
        MIN(x.d)::text                 AS from_date,
        MAX(x.d)::text                 AS to_date
    FROM x {join}
    GROUP BY {group}
    ORDER BY {order}
    LIMIT {lim}
    """
    result = await db.execute(text(sql), params)
    return [dict(r) for r in result.mappings().all() if r["invoice_count"] or r["credit_notes_before_gst"]]


async def query_production_lots(
    db: AsyncSession, company_id: str,
    status: str | None = None, limit: int = 10
) -> list[dict]:
    params: dict = {"cid": company_id, "limit": limit}
    extra = ""
    if status:
        extra = "AND pl.status = :status"
        params["status"] = status.strip().lower()
    sql = f"""
    SELECT
        pl.lot_number,
        (pl.created_at AT TIME ZONE 'Asia/Kolkata')::date::text AS started_on,
        pl.status,
        pl.planned_qty,
        pl.actual_qty,
        pl.delivery_date::text        AS delivery_date,
        s.code                        AS style_code,
        s.name                        AS style_name,
        c.legal_name                  AS customer_name
    FROM production_lots pl
    LEFT JOIN styles s ON s.id = pl.style_id
    LEFT JOIN customers c ON c.id = pl.customer_id
    WHERE pl.company_id = :cid {extra}
    ORDER BY pl.created_at DESC
    LIMIT :limit
    """
    result = await db.execute(text(sql), params)
    return [dict(r) for r in result.mappings().all()]


async def query_vendor_outstanding(db: AsyncSession, company_id: str) -> list[dict]:
    """What is owed to each vendor: total − paid − debit notes on each confirmed or imported
    GRN still owing (as payable ageing)."""
    sql = f"""
    SELECT
        v.name AS vendor_name,
        v.vendor_type,
        COUNT(*)                      AS open_grns,
        SUM(pe.total_amount)::float   AS grn_total,
        SUM(COALESCE(pe.paid_amount, 0))::float AS paid,
        SUM({OWED_SQL})::float        AS outstanding
    FROM purchase_entries pe
    JOIN vendors v ON v.id = pe.vendor_id
    WHERE pe.company_id = :cid
      AND pe.status NOT IN ('draft', 'cancelled')
      AND {OWED_SQL} > 0
    GROUP BY v.name, v.vendor_type
    ORDER BY outstanding DESC
    LIMIT 100
    """
    result = await db.execute(text(sql), {"cid": company_id})
    return [dict(r) for r in result.mappings().all()]


async def query_purchase_orders(
    db: AsyncSession, company_id: str,
    status: str | None = None, limit: int = 10
) -> list[dict]:
    params: dict = {"cid": company_id, "limit": limit}
    extra = ""
    if status:
        extra = "AND po.status = :status"
        params["status"] = status.strip().lower()
    sql = f"""
    SELECT
        po.po_number,
        po.order_date::text           AS order_date,
        po.status,
        po.expected_date::text        AS expected_date,
        v.name                        AS vendor_name,
        po.total_amount::float        AS total_amount
    FROM purchase_orders po
    JOIN vendors v ON v.id = po.vendor_id
    WHERE po.company_id = :cid AND po.deleted_at IS NULL {extra}
    ORDER BY po.order_date DESC, po.created_at DESC
    LIMIT :limit
    """
    result = await db.execute(text(sql), params)
    return [dict(r) for r in result.mappings().all()]


def to_json(data: object) -> str:
    return json.dumps(data, default=str)
