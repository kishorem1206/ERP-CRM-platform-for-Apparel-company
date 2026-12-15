"""Yarn and fabric reports: purchases, consumption, FIFO valuation, fabric
production batches, wastage and rejection, cost per kg, ageing, and fabric
used by each garment lot.

Valuation is FIFO: every batch's remaining quantity at that batch's own cost
(never the latest price or an average). Stock booked before batches existed
is shown as "Older stock" at the average of those receipts.

Same report shape as Retail ({title, columns, rows, totals}) so the screen,
Excel and PDF all match; exports reuse retail_reports.to_xlsx / to_pdf.
"""
from datetime import date, timedelta
from decimal import Decimal
from typing import Any
from uuid import UUID

from sqlalchemy import text

from app.domain.business_rules import BusinessRulesError

ZERO = Decimal("0")

REPORTS: dict[str, dict[str, Any]] = {
    "yarn_movement": {"title": "Yarn Purchase & Consumption", "description": "Per yarn: opening stock, bought, used in fabric, issued to lots, other moves and closing stock, with FIFO values."},
    "yarn_valuation": {"title": "Yarn FIFO Valuation", "description": "Every yarn batch in stock at its own cost.", "as_of": True},
    "fabric_production": {"title": "Fabric Production Batches", "description": "Each yarn-to-fabric production: yarn in, fabric out, cost per kg."},
    "fabric_purchases": {"title": "Fabric Purchase History", "description": "Fabric received on GRNs, batch by batch, at landed cost."},
    "fabric_valuation": {"title": "Fabric FIFO Valuation", "description": "Every fabric batch in stock at its own cost.", "as_of": True},
    "fabric_wastage": {"title": "Fabric Wastage & Rejection", "description": "Loss at each process against its tolerance."},
    "fabric_cost_per_kg": {"title": "Fabric Cost per Kg", "description": "Batches received per fabric SKU: made vs bought, cost per kg."},
    "fabric_ageing": {"title": "Fabric Stock Ageing", "description": "Fabric in stock by how long it has been held.", "as_of": True},
    "fabric_by_lot": {"title": "Fabric Consumption by Garment Lot", "description": "Fabric batches issued to each production lot, less returns, at FIFO cost."},
}


def _col(key: str, header: str, kind: str = "text") -> dict:
    return {"key": key, "header": header, "type": kind}


def _total(label: str, value, kind: str = "money") -> dict:
    return {"label": label, "value": value, "type": kind}


def hide_money(report: dict) -> dict:
    """The report without its money columns and totals, for users who may
    see stock but not its cost (no inventory.value)."""
    money = {c["key"] for c in report["columns"] if c["type"] == "money"}
    return {**report,
            "columns": [c for c in report["columns"] if c["key"] not in money],
            "rows": [{k: v for k, v in r.items() if k not in money} for r in report["rows"]],
            "totals": [t for t in report["totals"] if t["type"] != "money"]}


class FabricReports:
    def __init__(self, db):
        self.db = db

    async def _rows(self, sql: str, **params) -> list[dict]:
        return [dict(r) for r in (await self.db.execute(text(sql), params)).mappings().all()]

    @staticmethod
    def _sum(rows, key) -> Decimal:
        return sum((Decimal(r[key] or 0) for r in rows), ZERO)

    async def run(self, key: str, company_id: UUID, start: date, end: date) -> dict:
        if key not in REPORTS:
            raise BusinessRulesError("NOT_FOUND", "No such report")
        if start > end:
            raise BusinessRulesError("BAD_RANGE", "The start date is after the end date.")
        out = await getattr(self, key)(str(company_id), start, end)
        return {"key": key, "title": REPORTS[key]["title"], **out}

    # Batches with stock, valued FIFO; untracked stock is one "Older stock" row.
    # The item and SKU come from the stock rows, not the batch: batches made in
    # the older yarn / fabric batch form may have no item linked.
    async def _valuation(self, cid: str, kind: str, as_of: date | None = None) -> list[dict]:
        upto = "AND t.transaction_date <= :asof" if as_of else ""
        return await self._rows(f"""
            WITH tracked AS (
                SELECT l.id AS lot_id, l.lot_number, t.product_id, t.variant_id, t.warehouse_id,
                       SUM(t.quantity * t.direction) AS qty, l.unit_cost,
                       COALESCE(l.received_date, l.invoice_date, l.created_at::date) AS received_date, l.source_type
                FROM inventory_transactions t JOIN inventory_lots l ON l.id = t.lot_id
                WHERE t.company_id = :cid {upto}
                GROUP BY l.id, l.lot_number, t.product_id, t.variant_id, t.warehouse_id, l.unit_cost, received_date, l.source_type
                HAVING SUM(t.quantity * t.direction) > 0
            ), untracked AS (
                SELECT NULL::uuid AS lot_id, 'Older stock' AS lot_number, t.product_id, t.variant_id, t.warehouse_id,
                       SUM(t.quantity * t.direction) AS qty,
                       SUM(CASE WHEN t.direction = 1 THEN t.quantity * t.unit_cost END)
                         / NULLIF(SUM(CASE WHEN t.direction = 1 THEN t.quantity END), 0) AS unit_cost,
                       MIN(t.transaction_date) AS received_date, 'before batches' AS source_type
                FROM inventory_transactions t
                WHERE t.company_id = :cid AND t.lot_id IS NULL {upto}
                GROUP BY t.product_id, t.variant_id, t.warehouse_id
                HAVING SUM(t.quantity * t.direction) > 0
            )
            SELECT x.product_id, x.lot_number, p.name AS product, COALESCE(v.sku, p.code) AS sku, w.name AS warehouse, x.source_type, x.received_date,
                   GREATEST(0, COALESCE(CAST(:asof AS date), (now() AT TIME ZONE 'Asia/Kolkata')::date) - x.received_date) AS age_days, x.qty, ROUND(x.unit_cost, 4) AS unit_cost,
                   ROUND(x.qty * COALESCE(x.unit_cost, 0), 2) AS value
            FROM (SELECT * FROM tracked UNION ALL SELECT * FROM untracked) x
            JOIN products p ON p.id = x.product_id
            LEFT JOIN product_variants v ON v.id = x.variant_id
            LEFT JOIN warehouses w ON w.id = x.warehouse_id
            WHERE p.product_type = :kind
            ORDER BY p.name, v.sku NULLS FIRST, x.received_date
        """, cid=cid, kind=kind, asof=as_of)

    async def _valuation_report(self, cid: str, kind: str) -> dict:
        rows = await self._valuation(cid, kind)
        return {
            "columns": [_col("product", "Item"), _col("sku", "SKU"), _col("lot_number", "Batch"), _col("warehouse", "Warehouse"),
                        _col("source_type", "Source"), _col("received_date", "Received", "date"), _col("age_days", "Age (days)", "int"),
                        _col("qty", "Quantity", "qty"), _col("unit_cost", "Cost / unit", "money"), _col("value", "Value", "money")],
            "rows": rows,
            "totals": [_total("Quantity", self._sum(rows, "qty"), "qty"), _total("FIFO value", self._sum(rows, "value"))],
        }

    async def yarn_valuation(self, cid, start, end):
        return await self._valuation_report(cid, "yarn")

    async def fabric_valuation(self, cid, start, end):
        return await self._valuation_report(cid, "fabric")

    # Every movement is in exactly one column, so
    # opening + bought + other in - used - issued - other out = closing.
    # Batch splits and transfers move stock within the company and are left out.
    async def yarn_movement(self, cid, start, end):
        rows = await self._rows("""
            WITH m AS (
                SELECT t.product_id, t.transaction_date AS d, t.quantity * t.direction AS q,
                       COALESCE(t.total_cost, t.quantity * t.unit_cost, 0) * t.direction AS v, t.direction,
                       CASE WHEN t.reference_type IN ('purchase_entry', 'lot') THEN 'bought'
                            WHEN t.reference_type IN ('fabric_production', 'fabric_production_return') THEN 'used'
                            WHEN t.reference_type IN ('material_issue', 'mis_return') THEN 'issued'
                            ELSE 'other' END AS kind
                FROM inventory_transactions t
                WHERE t.company_id = :cid AND t.transaction_date <= :t
                  AND t.transaction_type NOT IN ('batch_split', 'transfer_in', 'transfer_out')
            )
            SELECT p.id AS product_id, p.name AS yarn,
                   COALESCE(SUM(m.q) FILTER (WHERE m.d < :f), 0) AS opening_qty,
                   COALESCE(SUM(m.q) FILTER (WHERE m.d >= :f AND m.kind = 'bought'), 0) AS bought_qty,
                   COALESCE(SUM(m.v) FILTER (WHERE m.d >= :f AND m.kind = 'bought'), 0) AS bought_value,
                   COALESCE(SUM(m.q) FILTER (WHERE m.d >= :f AND m.kind = 'other' AND m.direction = 1), 0) AS other_in_qty,
                   COALESCE(-SUM(m.q) FILTER (WHERE m.d >= :f AND m.kind = 'used'), 0) AS used_qty,
                   COALESCE(-SUM(m.v) FILTER (WHERE m.d >= :f AND m.kind = 'used'), 0) AS used_value,
                   COALESCE(-SUM(m.q) FILTER (WHERE m.d >= :f AND m.kind = 'issued'), 0) AS issued_qty,
                   COALESCE(-SUM(m.v) FILTER (WHERE m.d >= :f AND m.kind = 'issued'), 0) AS issued_value,
                   COALESCE(-SUM(m.q) FILTER (WHERE m.d >= :f AND m.kind = 'other' AND m.direction = -1), 0) AS other_out_qty,
                   COALESCE(SUM(m.q), 0) AS closing_qty,
                   COUNT(*) FILTER (WHERE m.d >= :f) AS moves
            FROM products p JOIN m ON m.product_id = p.id
            WHERE p.company_id = :cid AND p.product_type = 'yarn'
            GROUP BY p.id, p.name, p.code
            ORDER BY p.name
        """, cid=cid, f=start, t=end)
        rows = [r for r in rows if r["moves"] or r["opening_qty"] or r["closing_qty"]]

        async def values(as_of):
            out: dict = {}
            for v in await self._valuation(cid, "yarn", as_of):
                out[v["product_id"]] = out.get(v["product_id"], ZERO) + Decimal(v["value"] or 0)
            return out
        opening, closing = await values(start - timedelta(days=1)), await values(end)
        for r in rows:
            r["opening_value"] = opening.get(r["product_id"], ZERO)
            r["closing_value"] = closing.get(r["product_id"], ZERO)
        return {
            "columns": [_col("yarn", "Yarn"), _col("opening_qty", "Opening", "qty"), _col("opening_value", "Opening (₹)", "money"),
                        _col("bought_qty", "Bought", "qty"), _col("bought_value", "Bought (₹)", "money"),
                        _col("other_in_qty", "Other in", "qty"), _col("used_qty", "Used in fabric", "qty"),
                        _col("used_value", "Used (₹, FIFO)", "money"), _col("issued_qty", "Issued to lots", "qty"),
                        _col("issued_value", "Issued (₹, FIFO)", "money"), _col("other_out_qty", "Other out", "qty"),
                        _col("closing_qty", "Closing", "qty"), _col("closing_value", "Closing (₹, FIFO)", "money")],
            "rows": rows,
            "totals": [_total("Opening", self._sum(rows, "opening_value")), _total("Bought", self._sum(rows, "bought_value")),
                       _total("Used in fabric", self._sum(rows, "used_value")), _total("Issued to lots", self._sum(rows, "issued_value")),
                       _total("Closing", self._sum(rows, "closing_value"))],
        }

    async def fabric_production(self, cid, start, end):
        rows = await self._rows("""
            SELECT fp.production_number, fp.status, p.name AS fabric, COALESCE(v.sku, p.code) AS sku,
                   COALESCE(fp.completed_date, fp.start_date, fp.created_at::date) AS day,
                   (SELECT COALESCE(SUM(i.quantity - i.returned_qty), 0) FROM fabric_production_inputs i WHERE i.production_id = fp.id) AS yarn_qty,
                   fp.output_qty, fp.rejected_qty,
                   CASE WHEN fp.status = 'completed' THEN
                       (SELECT COALESCE(SUM(i.quantity - i.returned_qty), 0) FROM fabric_production_inputs i WHERE i.production_id = fp.id)
                       - COALESCE(fp.output_qty, 0) - COALESCE(fp.rejected_qty, 0) END AS wastage_qty,
                   fp.yarn_cost, fp.process_cost, fp.other_cost, fp.total_cost, ROUND(fp.cost_per_unit, 2) AS cost_per_kg,
                   ol.lot_number AS output_batch
            FROM fabric_productions fp JOIN products p ON p.id = fp.product_id
            LEFT JOIN product_variants v ON v.id = fp.variant_id
            LEFT JOIN inventory_lots ol ON ol.id = fp.output_lot_id
            WHERE fp.company_id = :cid AND fp.status IN ('in_process', 'completed')
              AND COALESCE(fp.completed_date, fp.start_date, fp.created_at::date) BETWEEN :f AND :t
            ORDER BY day, fp.production_number
        """, cid=cid, f=start, t=end)
        for r in rows:
            r["wastage_pct"] = (Decimal(r["wastage_qty"]) / Decimal(r["yarn_qty"]) * 100).quantize(Decimal("0.01")) \
                if r["wastage_qty"] is not None and r["yarn_qty"] else None
        return {
            "columns": [_col("production_number", "No."), _col("day", "Date", "date"), _col("fabric", "Fabric"), _col("sku", "SKU"),
                        _col("status", "Status"), _col("yarn_qty", "Yarn used", "qty"), _col("output_qty", "Fabric out", "qty"),
                        _col("rejected_qty", "Rejected", "qty"), _col("wastage_qty", "Wastage", "qty"), _col("wastage_pct", "Wastage %", "pct"),
                        _col("yarn_cost", "Yarn cost", "money"), _col("process_cost", "Processing", "money"),
                        _col("other_cost", "Other", "money"), _col("total_cost", "Total", "money"),
                        _col("cost_per_kg", "Cost / kg", "money"), _col("output_batch", "Batch")],
            "rows": rows,
            "totals": [_total("Fabric made", self._sum(rows, "output_qty"), "qty"), _total("Total cost", self._sum(rows, "total_cost"))],
        }

    async def fabric_purchases(self, cid, start, end):
        rows = await self._rows("""
            SELECT pe.entry_date AS day, pe.entry_number, po.po_number, ven.name AS supplier, pe.invoice_number,
                   p.name AS fabric, COALESCE(v.sku, p.code) AS sku, l.lot_number, i.supplier_batch_no, i.accepted_qty AS qty, i.rejected_qty,
                   i.unit_price AS rate, i.additional_cost, l.unit_cost AS landed_cost,
                   ROUND(i.accepted_qty * COALESCE(l.unit_cost, i.unit_price), 2) AS value, l.quality_status
            FROM purchase_entry_items i
            JOIN purchase_entries pe ON pe.id = i.purchase_entry_id
            JOIN products p ON p.id = i.product_id
            LEFT JOIN purchase_orders po ON po.id = pe.purchase_order_id
            LEFT JOIN vendors ven ON ven.id = pe.vendor_id
            LEFT JOIN product_variants v ON v.id = i.variant_id
            LEFT JOIN inventory_lots l ON l.id = i.lot_id
            WHERE pe.company_id = :cid AND p.product_type = 'fabric' AND pe.status <> 'cancelled'
              AND pe.entry_date BETWEEN :f AND :t
            ORDER BY pe.entry_date, pe.entry_number
        """, cid=cid, f=start, t=end)
        return {
            "columns": [_col("day", "Date", "date"), _col("entry_number", "GRN"), _col("po_number", "PO"), _col("supplier", "Supplier"),
                        _col("invoice_number", "Invoice"), _col("fabric", "Fabric"), _col("sku", "SKU"), _col("lot_number", "Batch"),
                        _col("supplier_batch_no", "Supplier batch"), _col("qty", "Accepted", "qty"), _col("rejected_qty", "Rejected", "qty"),
                        _col("rate", "Rate", "money"), _col("additional_cost", "Other charges", "money"),
                        _col("landed_cost", "Landed / unit", "money"), _col("value", "Value", "money"), _col("quality_status", "QC")],
            "rows": rows,
            "totals": [_total("Fabric bought", self._sum(rows, "qty"), "qty"), _total("Value", self._sum(rows, "value"))],
        }

    async def fabric_wastage(self, cid, start, end):
        rows = await self._rows("""
            SELECT fp.production_number, p.name AS fabric, pr.seq, pr.process_name, pr.mode, ven.name AS job_worker,
                   pr.input_qty, pr.output_qty, pr.wastage_qty, pr.rejected_qty, pr.tolerance_pct,
                   CASE WHEN pr.input_qty > 0 AND pr.output_qty IS NOT NULL
                        THEN ROUND((pr.input_qty - pr.output_qty) / pr.input_qty * 100, 2) END AS loss_pct,
                   pr.status, COALESCE(pr.completed_date, pr.start_date) AS day
            FROM fabric_production_processes pr
            JOIN fabric_productions fp ON fp.id = pr.production_id
            JOIN products p ON p.id = fp.product_id
            LEFT JOIN vendors ven ON ven.id = pr.vendor_id
            WHERE fp.company_id = :cid AND fp.status IN ('in_process', 'completed') AND pr.status IN ('in_process', 'completed')
              AND COALESCE(pr.completed_date, pr.start_date, fp.created_at::date) BETWEEN :f AND :t
            ORDER BY fp.production_number, pr.seq
        """, cid=cid, f=start, t=end)
        for r in rows:
            r["over_tolerance"] = "Yes" if r["loss_pct"] is not None and r["tolerance_pct"] is not None and r["loss_pct"] > r["tolerance_pct"] else ""
        return {
            "columns": [_col("production_number", "Production"), _col("fabric", "Fabric"), _col("process_name", "Process"),
                        _col("mode", "In / out"), _col("job_worker", "Job worker"), _col("input_qty", "In", "qty"),
                        _col("output_qty", "Out", "qty"), _col("wastage_qty", "Wastage", "qty"), _col("rejected_qty", "Rejected", "qty"),
                        _col("loss_pct", "Loss %", "pct"), _col("tolerance_pct", "Tolerance %", "pct"), _col("over_tolerance", "Over?")],
            "rows": rows,
            "totals": [_total("Wastage", self._sum(rows, "wastage_qty"), "qty"), _total("Rejected", self._sum(rows, "rejected_qty"), "qty")],
        }

    # A batch's quantity is what it first received (stock in, opening split,
    # adjustment); batches that only moved stock (transfers) are left out.
    async def fabric_cost_per_kg(self, cid, start, end):
        rows = await self._rows("""
            WITH rec AS (
                SELECT t.lot_id, (array_agg(t.product_id))[1] AS product_id, (array_agg(t.variant_id))[1] AS variant_id,
                       SUM(t.quantity) AS qty
                FROM inventory_transactions t
                WHERE t.company_id = :cid AND t.lot_id IS NOT NULL AND t.direction = 1
                  AND t.transaction_type IN ('stock_in', 'adjustment', 'batch_split', 'receipt')
                GROUP BY t.lot_id
            )
            SELECT p.name AS fabric, COALESCE(v.sku, p.code) AS sku,
                   COUNT(*) FILTER (WHERE l.source_type = 'production') AS made_batches,
                   COUNT(*) FILTER (WHERE l.source_type = 'purchase') AS bought_batches,
                   COUNT(*) FILTER (WHERE l.source_type = 'dyeing') AS dyed_batches,
                   COUNT(*) FILTER (WHERE l.source_type NOT IN ('production', 'purchase', 'dyeing')) AS other_batches,
                   SUM(r.qty) AS qty, ROUND(SUM(r.qty * l.unit_cost) / NULLIF(SUM(r.qty), 0), 2) AS avg_cost,
                   ROUND(MIN(l.unit_cost), 2) AS min_cost, ROUND(MAX(l.unit_cost), 2) AS max_cost,
                   ROUND(SUM(r.qty * l.unit_cost) FILTER (WHERE l.source_type = 'production')
                         / NULLIF(SUM(r.qty) FILTER (WHERE l.source_type = 'production'), 0), 2) AS made_cost,
                   ROUND(SUM(r.qty * l.unit_cost) FILTER (WHERE l.source_type = 'purchase')
                         / NULLIF(SUM(r.qty) FILTER (WHERE l.source_type = 'purchase'), 0), 2) AS bought_cost,
                   ROUND(SUM(r.qty * l.unit_cost) FILTER (WHERE l.source_type = 'dyeing')
                         / NULLIF(SUM(r.qty) FILTER (WHERE l.source_type = 'dyeing'), 0), 2) AS dyed_cost
            FROM rec r
            JOIN inventory_lots l ON l.id = r.lot_id
            JOIN products p ON p.id = r.product_id
            LEFT JOIN product_variants v ON v.id = r.variant_id
            WHERE l.company_id = :cid AND p.product_type = 'fabric' AND l.unit_cost IS NOT NULL AND r.qty > 0
              AND COALESCE(l.received_date, l.invoice_date, l.created_at::date) BETWEEN :f AND :t
            GROUP BY p.id, p.name, v.id, v.sku, p.code ORDER BY p.name, v.sku NULLS FIRST
        """, cid=cid, f=start, t=end)
        return {
            "columns": [_col("fabric", "Fabric"), _col("sku", "SKU"), _col("made_batches", "Made", "int"),
                        _col("bought_batches", "Bought", "int"), _col("dyed_batches", "Dyed", "int"),
                        _col("other_batches", "Other", "int"), _col("qty", "Quantity", "qty"),
                        _col("avg_cost", "Avg cost / kg", "money"), _col("made_cost", "Made / kg", "money"),
                        _col("bought_cost", "Bought / kg", "money"), _col("dyed_cost", "Dyed / kg", "money"),
                        _col("min_cost", "Lowest", "money"), _col("max_cost", "Highest", "money")],
            "rows": rows,
            "totals": [_total("Quantity", self._sum(rows, "qty"), "qty")],
        }

    async def fabric_ageing(self, cid, start, end):
        batches = await self._valuation(cid, "fabric")
        buckets = [("d0_30", 0, 30), ("d31_60", 31, 60), ("d61_90", 61, 90), ("d90_plus", 91, 10 ** 6)]
        by_sku: dict[tuple, dict] = {}
        for b in batches:
            key = (b["product"], b["sku"])
            row = by_sku.setdefault(key, {"fabric": b["product"], "sku": b["sku"], "qty": ZERO, "value": ZERO,
                                          **{k: ZERO for k, _, _ in buckets}, "oldest_days": 0})
            age = b["age_days"] or 0
            for k, lo, hi in buckets:
                if lo <= age <= hi:
                    row[k] += Decimal(b["qty"])
            row["qty"] += Decimal(b["qty"])
            row["value"] += Decimal(b["value"] or 0)
            row["oldest_days"] = max(row["oldest_days"], age)
        rows = list(by_sku.values())
        return {
            "columns": [_col("fabric", "Fabric"), _col("sku", "SKU"), _col("d0_30", "0–30 days", "qty"), _col("d31_60", "31–60", "qty"),
                        _col("d61_90", "61–90", "qty"), _col("d90_plus", "Over 90", "qty"), _col("qty", "Total", "qty"),
                        _col("value", "Value (FIFO)", "money"), _col("oldest_days", "Oldest (days)", "int")],
            "rows": rows,
            "totals": [_total("Over 90 days", self._sum(rows, "d90_plus"), "qty"), _total("Value", self._sum(rows, "value"))],
        }

    async def fabric_by_lot(self, cid, start, end):
        rows = await self._rows("""
            SELECT pl.lot_number, CASE WHEN coalesce(s.code, '') IN ('', s.name) THEN s.name ELSE s.code || ' · ' || s.name END AS style, mi.issue_number, mi.issue_date AS day, p.name AS fabric, COALESCE(v.sku, p.code) AS sku,
                   l.lot_number AS batch, l.source_type, it.issued_qty AS qty, it.unit_cost,
                   COALESCE(it.returned_qty, 0) AS returned_qty,
                   it.issued_qty - COALESCE(it.returned_qty, 0) AS net_qty,
                   ROUND((it.issued_qty - COALESCE(it.returned_qty, 0)) * COALESCE(it.unit_cost, 0), 2) AS net_value
            FROM material_issue_items it
            JOIN material_issues mi ON mi.id = it.material_issue_id
            JOIN production_lots pl ON pl.id = mi.production_lot_id
            LEFT JOIN styles s ON s.id = pl.style_id
            JOIN products p ON p.id = it.product_id
            LEFT JOIN product_variants v ON v.id = it.variant_id
            LEFT JOIN inventory_lots l ON l.id = it.lot_id
            WHERE mi.company_id = :cid AND p.product_type = 'fabric' AND mi.issue_date BETWEEN :f AND :t
            ORDER BY pl.lot_number, mi.issue_date, mi.issue_number
        """, cid=cid, f=start, t=end)
        return {
            "columns": [_col("lot_number", "Lot"), _col("style", "Style"), _col("day", "Date", "date"), _col("issue_number", "MIS"),
                        _col("fabric", "Fabric"), _col("sku", "SKU"), _col("batch", "Batch"), _col("source_type", "Source"),
                        _col("qty", "Issued", "qty"), _col("returned_qty", "Returned", "qty"), _col("net_qty", "Net used", "qty"),
                        _col("unit_cost", "FIFO cost", "money"), _col("net_value", "Net value", "money")],
            "rows": rows,
            "totals": [_total("Issued", self._sum(rows, "qty"), "qty"), _total("Returned", self._sum(rows, "returned_qty"), "qty"),
                       _total("Net used", self._sum(rows, "net_qty"), "qty"), _total("Net value", self._sum(rows, "net_value"))],
        }
