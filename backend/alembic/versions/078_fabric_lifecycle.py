"""Fabric lifecycle: batches as FIFO layers, yarn-to-fabric production,
batch reservations for garment lots.

- inventory_lots (the batch / FIFO layer table) gains where it came from
  (source_type / source_id), supplier batch no., received and manufactured
  dates, home warehouse and storage location, quality status and rejected qty.
  Every receipt now opens a batch (GRN lines included), so each keeps its own
  cost and the FIFO ledger is the stock_out rows that carry its lot_id.
- purchase_entry_items.additional_cost: freight and other charges on a GRN
  line, folded into that batch's unit cost (GST is not, it's input credit).
- fabric_productions / _inputs / _processes: yarn issued (FIFO, one input row
  per batch consumed) -> configurable processes (knitting, dyeing,
  compacting...) -> a fabric batch costed at yarn + process + other costs
  over the usable output.
- lot_material_allocations: fabric batches reserved for a garment lot and
  issued against it.

Revision ID: 078_fabric_lifecycle
Revises: 077_sku_dyeing_style_images
"""
import sqlalchemy as sa
from alembic import op
from sqlalchemy.dialects.postgresql import UUID

revision = "078_fabric_lifecycle"
down_revision = "077_sku_dyeing_style_images"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.add_column("inventory_lots", sa.Column("source_type", sa.String(30)))
    op.add_column("inventory_lots", sa.Column("source_id", UUID(as_uuid=True)))
    op.add_column("inventory_lots", sa.Column("supplier_batch_no", sa.String(100)))
    op.add_column("inventory_lots", sa.Column("received_date", sa.Date))
    op.add_column("inventory_lots", sa.Column("manufactured_date", sa.Date))
    op.add_column("inventory_lots", sa.Column("warehouse_id", UUID(as_uuid=True), sa.ForeignKey("warehouses.id")))
    op.add_column("inventory_lots", sa.Column("location_id", UUID(as_uuid=True), sa.ForeignKey("warehouse_locations.id")))
    op.add_column("inventory_lots", sa.Column("quality_status", sa.String(20), nullable=False, server_default="passed"))
    op.add_column("inventory_lots", sa.Column("rejected_qty", sa.Numeric(15, 3), nullable=False, server_default="0"))
    op.execute("UPDATE inventory_lots SET source_type = 'manual', received_date = COALESCE(invoice_date, created_at::date)")
    # Unit costs keep 4 decimals so a batch made at 18,500 / 140 kg is valued
    # at exactly what went in (132.1429, not 132.14); totals stay at paise.
    for table in ("inventory_lots", "inventory_transactions", "material_issue_items"):
        op.alter_column(table, "unit_cost", type_=sa.Numeric(15, 4), existing_type=sa.Numeric(15, 2))
    op.create_index("ix_inventory_lots_fifo", "inventory_lots", ["company_id", "product_id", "received_date"])

    op.add_column("purchase_entry_items", sa.Column("additional_cost", sa.Numeric(15, 2), nullable=False, server_default="0"))
    op.add_column("purchase_entry_items", sa.Column("supplier_batch_no", sa.String(100)))

    op.create_table(
        "fabric_productions",
        sa.Column("id", UUID(as_uuid=True), primary_key=True),
        sa.Column("company_id", UUID(as_uuid=True), sa.ForeignKey("companies.id"), nullable=False),
        sa.Column("production_number", sa.String(30), nullable=False),
        sa.Column("product_id", UUID(as_uuid=True), sa.ForeignKey("products.id"), nullable=False),
        sa.Column("variant_id", UUID(as_uuid=True), sa.ForeignKey("product_variants.id")),
        sa.Column("output_warehouse_id", UUID(as_uuid=True), sa.ForeignKey("warehouses.id")),
        sa.Column("planned_output_qty", sa.Numeric(15, 3)),
        sa.Column("status", sa.String(20), nullable=False, server_default="draft"),
        sa.Column("start_date", sa.Date),
        sa.Column("completed_date", sa.Date),
        sa.Column("output_qty", sa.Numeric(15, 3)),
        sa.Column("rejected_qty", sa.Numeric(15, 3)),
        sa.Column("yarn_cost", sa.Numeric(15, 2), nullable=False, server_default="0"),
        sa.Column("process_cost", sa.Numeric(15, 2), nullable=False, server_default="0"),
        sa.Column("other_cost", sa.Numeric(15, 2), nullable=False, server_default="0"),
        sa.Column("total_cost", sa.Numeric(15, 2)),
        sa.Column("cost_per_unit", sa.Numeric(15, 4)),
        sa.Column("output_lot_id", UUID(as_uuid=True), sa.ForeignKey("inventory_lots.id")),
        sa.Column("gsm", sa.Numeric(8, 2)),
        sa.Column("dia", sa.Numeric(8, 2)),
        sa.Column("colour", sa.String(100)),
        sa.Column("knit_type", sa.String(100)),
        sa.Column("quality_status", sa.String(20)),
        sa.Column("notes", sa.Text),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("updated_at", sa.DateTime(timezone=True)),
        sa.Column("created_by", UUID(as_uuid=True), sa.ForeignKey("users.id")),
        sa.UniqueConstraint("company_id", "production_number", name="uq_fabric_productions_number"),
    )
    op.create_table(
        "fabric_production_inputs",
        sa.Column("id", UUID(as_uuid=True), primary_key=True),
        sa.Column("production_id", UUID(as_uuid=True), sa.ForeignKey("fabric_productions.id", ondelete="CASCADE"), nullable=False),
        sa.Column("product_id", UUID(as_uuid=True), sa.ForeignKey("products.id"), nullable=False),
        sa.Column("variant_id", UUID(as_uuid=True), sa.ForeignKey("product_variants.id")),
        sa.Column("inventory_lot_id", UUID(as_uuid=True), sa.ForeignKey("inventory_lots.id")),
        sa.Column("warehouse_id", UUID(as_uuid=True), sa.ForeignKey("warehouses.id"), nullable=False),
        sa.Column("quantity", sa.Numeric(15, 3), nullable=False),
        sa.Column("returned_qty", sa.Numeric(15, 3), nullable=False, server_default="0"),
        sa.Column("unit_id", UUID(as_uuid=True), sa.ForeignKey("units.id"), nullable=False),
        sa.Column("unit_cost", sa.Numeric(15, 4), nullable=False),
        sa.Column("total_cost", sa.Numeric(15, 2), nullable=False),
        sa.Column("inv_transaction_id", UUID(as_uuid=True), sa.ForeignKey("inventory_transactions.id")),
        sa.Column("issue_date", sa.Date, nullable=False),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False),
    )
    op.create_table(
        "fabric_production_processes",
        sa.Column("id", UUID(as_uuid=True), primary_key=True),
        sa.Column("production_id", UUID(as_uuid=True), sa.ForeignKey("fabric_productions.id", ondelete="CASCADE"), nullable=False),
        sa.Column("seq", sa.SmallInteger, nullable=False),
        sa.Column("process_name", sa.String(100), nullable=False),
        sa.Column("mode", sa.String(20), nullable=False, server_default="internal"),
        sa.Column("vendor_id", UUID(as_uuid=True), sa.ForeignKey("vendors.id")),
        sa.Column("input_qty", sa.Numeric(15, 3)),
        sa.Column("input_unit", sa.String(20)),
        sa.Column("output_qty", sa.Numeric(15, 3)),
        sa.Column("output_unit", sa.String(20)),
        sa.Column("wastage_qty", sa.Numeric(15, 3)),
        sa.Column("rejected_qty", sa.Numeric(15, 3)),
        sa.Column("tolerance_pct", sa.Numeric(6, 2)),
        sa.Column("rate", sa.Numeric(15, 4)),
        sa.Column("cost", sa.Numeric(15, 2)),
        sa.Column("start_date", sa.Date),
        sa.Column("completed_date", sa.Date),
        sa.Column("status", sa.String(20), nullable=False, server_default="pending"),
        sa.Column("remarks", sa.Text),
    )
    op.create_table(
        "lot_material_allocations",
        sa.Column("id", UUID(as_uuid=True), primary_key=True),
        sa.Column("company_id", UUID(as_uuid=True), sa.ForeignKey("companies.id"), nullable=False),
        sa.Column("production_lot_id", UUID(as_uuid=True), sa.ForeignKey("production_lots.id", ondelete="CASCADE"), nullable=False),
        sa.Column("lot_material_id", UUID(as_uuid=True), sa.ForeignKey("lot_materials.id", ondelete="SET NULL")),
        sa.Column("product_id", UUID(as_uuid=True), sa.ForeignKey("products.id"), nullable=False),
        sa.Column("variant_id", UUID(as_uuid=True), sa.ForeignKey("product_variants.id")),
        sa.Column("inventory_lot_id", UUID(as_uuid=True), sa.ForeignKey("inventory_lots.id"), nullable=False),
        sa.Column("warehouse_id", UUID(as_uuid=True), sa.ForeignKey("warehouses.id"), nullable=False),
        sa.Column("quantity", sa.Numeric(15, 3), nullable=False),
        sa.Column("issued_qty", sa.Numeric(15, 3), nullable=False, server_default="0"),
        sa.Column("status", sa.String(20), nullable=False, server_default="reserved"),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("created_by", UUID(as_uuid=True), sa.ForeignKey("users.id")),
    )
    op.create_index("ix_lot_alloc_batch", "lot_material_allocations", ["inventory_lot_id", "status"])
    op.create_index("ix_lot_alloc_lot", "lot_material_allocations", ["production_lot_id"])


def downgrade() -> None:
    op.drop_index("ix_lot_alloc_lot", table_name="lot_material_allocations")
    op.drop_index("ix_lot_alloc_batch", table_name="lot_material_allocations")
    op.drop_table("lot_material_allocations")
    op.drop_table("fabric_production_processes")
    op.drop_table("fabric_production_inputs")
    op.drop_table("fabric_productions")
    op.drop_column("purchase_entry_items", "supplier_batch_no")
    op.drop_column("purchase_entry_items", "additional_cost")
    op.drop_index("ix_inventory_lots_fifo", table_name="inventory_lots")
    for table in ("inventory_lots", "inventory_transactions", "material_issue_items"):
        op.alter_column(table, "unit_cost", type_=sa.Numeric(15, 2), existing_type=sa.Numeric(15, 4))
    for col in ("rejected_qty", "quality_status", "location_id", "warehouse_id", "manufactured_date",
                "received_date", "supplier_batch_no", "source_id", "source_type"):
        op.drop_column("inventory_lots", col)
