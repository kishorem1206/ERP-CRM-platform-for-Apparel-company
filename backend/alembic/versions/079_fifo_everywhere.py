"""FIFO for all stock, older stock split into batches, process master for
fabric steps, yarn plans on fabric production.

1. Older stock -> batches. Stock booked before every receipt opened a batch
   (lot_id NULL) is replayed per item / warehouse in date order: receipts
   open layers, issues take the oldest first. What's still left of each
   receipt becomes its own batch at that receipt's cost (received on that
   receipt's date). Past issues are NOT rewritten; the move is recorded as a
   pair of 'batch_split' rows: one out of the untracked stock for the total,
   one into each batch. Quantity and value on hand don't change.
2. process_masters.used_for: garment / fabric / both, so style processes and
   fabric production steps pick from their own lists. Knitting, dyeing,
   compacting and finishing are added as fabric steps where missing.
3. fabric_production_processes.process_master_id; fabric_productions.
   production_lot_id (made for a garment lot) and fabric_production_yarn_plans
   (the style's yarn blend scaled to the fabric needed).

Revision ID: 079_fifo_everywhere
Revises: 078_fabric_lifecycle
"""
import uuid
from datetime import date
from decimal import Decimal

import sqlalchemy as sa
from alembic import op
from sqlalchemy.dialects.postgresql import UUID

revision = "079_fifo_everywhere"
down_revision = "078_fabric_lifecycle"
branch_labels = None
depends_on = None

FABRIC_STEPS = ["Knitting", "Dyeing", "Compacting", "Finishing"]
D0 = Decimal("0")


def _split_older_stock(conn) -> None:
    rows = conn.execute(sa.text("""
        SELECT t.id, t.company_id, t.product_id, t.variant_id, t.warehouse_id, t.direction, t.quantity, t.unit_cost,
               t.transaction_date, t.unit_id, t.material_type, p.product_type, p.cost_price
        FROM inventory_transactions t JOIN products p ON p.id = t.product_id
        WHERE t.lot_id IS NULL
        ORDER BY t.company_id, t.product_id, t.variant_id NULLS FIRST, t.warehouse_id,
                 t.transaction_date, t.direction DESC, t.created_at, t.id
    """)).fetchall()
    groups: dict[tuple, list] = {}
    for r in rows:
        groups.setdefault((r.company_id, r.product_id, r.variant_id, r.warehouse_id), []).append(r)

    users = {c: u for c, u in conn.execute(sa.text(
        "SELECT DISTINCT ON (company_id) company_id, id FROM users ORDER BY company_id, created_at")).fetchall()}
    seq: dict = {}
    today = date.today()

    for (company_id, product_id, variant_id, warehouse_id), txs in groups.items():
        layers: list[list] = []   # [qty, cost, date, source tx id]
        deficit = D0
        for t in txs:
            q = Decimal(t.quantity)
            if t.direction == 1:
                pay = min(deficit, q)
                deficit -= pay
                q -= pay
                if q > 0:
                    layers.append([q, Decimal(t.unit_cost or 0), t.transaction_date, t.id])
            else:
                while q > 0 and layers:
                    take = min(layers[0][0], q)
                    layers[0][0] -= take
                    q -= take
                    if layers[0][0] <= 0:
                        layers.pop(0)
                deficit += q
        balance = sum((Decimal(t.quantity) * t.direction for t in txs), D0)
        left = [l for l in layers if l[0] > 0]
        if balance <= 0 or not left or sum((l[0] for l in left), D0) != balance:
            continue   # nothing on hand (or a ledger that went negative): leave as is
        created_by = users.get(company_id)
        if created_by is None:
            continue
        priced = [t for t in txs if t.direction == 1 and t.unit_cost and t.unit_cost > 0]
        fallback = (sum((Decimal(t.quantity) * t.unit_cost for t in priced), D0) / sum((Decimal(t.quantity) for t in priced), D0)
                    if priced else Decimal(txs[0].cost_price or 0))
        last = txs[-1]
        total_value = D0
        ins = []
        for qty, cost, received, source_tx in left:
            cost = cost if cost > 0 else fallback
            n = seq.get(company_id)
            if n is None:
                n = conn.execute(sa.text(
                    "SELECT COUNT(*) FROM inventory_lots WHERE company_id = :c AND lot_number LIKE 'OB-%'"), {"c": company_id}).scalar()
            n += 1
            seq[company_id] = n
            lot_id = uuid.uuid4()
            conn.execute(sa.text("""
                INSERT INTO inventory_lots (id, company_id, lot_number, material_type, product_id, variant_id, unit_cost,
                    source_type, source_id, received_date, warehouse_id, quality_status, rejected_qty, notes, created_at, created_by,
                    split_by_colour, split_by_dia)
                VALUES (:id, :c, :num, :mt, :p, :v, :cost, 'opening', :src, :rd, :w, 'passed', 0,
                        'Older stock: what was left of this receipt, split into its own batch', now(), :u, false, false)
            """), {"id": lot_id, "c": company_id, "num": f"OB-{n:05d}", "mt": txs[0].product_type[:20], "p": product_id,
                   "v": variant_id, "cost": cost, "src": source_tx, "rd": received, "w": warehouse_id, "u": created_by})
            total_value += qty * cost
            ins.append((lot_id, qty, cost))
        common = {"c": company_id, "p": product_id, "v": variant_id, "w": warehouse_id, "unit": last.unit_id,
                  "mt": last.material_type, "d": today, "u": created_by}
        conn.execute(sa.text("""
            INSERT INTO inventory_transactions (id, company_id, transaction_type, reference_type, material_type, product_id,
                variant_id, warehouse_id, lot_id, quantity, unit_id, unit_cost, total_cost, direction, transaction_date, notes, created_by)
            VALUES (:id, :c, 'batch_split', 'batch_split', :mt, :p, :v, :w, NULL, :q, :unit, :cost, :total, -1, :d,
                    'Older stock moved into batches (FIFO by receipt)', :u)
        """), {**common, "id": uuid.uuid4(), "q": balance, "cost": (total_value / balance).quantize(Decimal("0.0001")),
               "total": total_value.quantize(Decimal("0.01"))})
        for lot_id, qty, cost in ins:
            conn.execute(sa.text("""
                INSERT INTO inventory_transactions (id, company_id, transaction_type, reference_type, material_type, product_id,
                    variant_id, warehouse_id, lot_id, quantity, unit_id, unit_cost, total_cost, direction, transaction_date, notes, created_by)
                VALUES (:id, :c, 'batch_split', 'batch_split', :mt, :p, :v, :w, :lot, :q, :unit, :cost, :total, 1, :d,
                        'Older stock moved into its batch', :u)
            """), {**common, "id": uuid.uuid4(), "lot": lot_id, "q": qty, "cost": cost, "total": (qty * cost).quantize(Decimal("0.01"))})


def upgrade() -> None:
    conn = op.get_bind()

    op.add_column("process_masters", sa.Column("used_for", sa.String(20), nullable=False, server_default="garment"))
    op.execute("""
        UPDATE process_masters SET used_for = 'both'
        WHERE lower(name) IN ('knitting', 'dyeing', 'compacting', 'finishing', 'printing', 'washing', 'raising', 'heat setting')
    """)
    for company_id in [r[0] for r in conn.execute(sa.text("SELECT id FROM companies")).fetchall()]:
        for i, name in enumerate(FABRIC_STEPS):
            conn.execute(sa.text("""
                INSERT INTO process_masters (id, company_id, name, default_unit, sort_order, is_active, created_at, used_for)
                SELECT CAST(:id AS uuid), CAST(:c AS uuid), CAST(:n AS varchar), 'kg', :s, true, now(), 'fabric'
                WHERE NOT EXISTS (SELECT 1 FROM process_masters WHERE company_id = CAST(:c AS uuid) AND lower(name) = lower(CAST(:n AS varchar)))
            """), {"id": str(uuid.uuid4()), "c": str(company_id), "n": name, "s": 100 + i})

    op.add_column("fabric_production_processes", sa.Column(
        "process_master_id", UUID(as_uuid=True), sa.ForeignKey("process_masters.id", ondelete="SET NULL")))
    op.add_column("fabric_productions", sa.Column(
        "production_lot_id", UUID(as_uuid=True), sa.ForeignKey("production_lots.id", ondelete="SET NULL")))
    op.create_table(
        "fabric_production_yarn_plans",
        sa.Column("id", UUID(as_uuid=True), primary_key=True),
        sa.Column("production_id", UUID(as_uuid=True), sa.ForeignKey("fabric_productions.id", ondelete="CASCADE"), nullable=False),
        sa.Column("product_id", UUID(as_uuid=True), sa.ForeignKey("products.id")),
        sa.Column("yarn_name", sa.String(200), nullable=False),
        sa.Column("consumption_pct", sa.Numeric(5, 2)),
        sa.Column("planned_qty", sa.Numeric(15, 3)),
    )

    _split_older_stock(conn)


def downgrade() -> None:
    op.drop_table("fabric_production_yarn_plans")
    op.drop_column("fabric_productions", "production_lot_id")
    op.drop_column("fabric_production_processes", "process_master_id")
    op.drop_column("process_masters", "used_for")
    # The older-stock split is kept: its batches and 'batch_split' rows are
    # balanced, so stock and value stay right either way.
