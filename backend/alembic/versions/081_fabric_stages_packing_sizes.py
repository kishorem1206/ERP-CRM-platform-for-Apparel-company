"""Yarn to Fabric by stages, vendor address, sizeable packing.

Fabric production picked by Style code, with the style's fabrics; yarn from
the warehouse or bought on a PO and delivered straight to the knitter;
knitting entries (texture, loop length, GSM, partial); dyeing per colour and
dia with extra rolls from stock; compacting per colour; and a fabric GRN per
colour/dia that costs and stocks it. No QC stage.

Only adds tables and nullable columns (fabric_productions.workflow defaults
to 'simple', so every existing production keeps working as before).

Revision ID: 081_fabric_stages_packing_sizes
Revises: 080_attachments_in_db
"""
import sqlalchemy as sa
from alembic import op
from sqlalchemy.dialects.postgresql import UUID

revision = "081_fabric_stages_packing_sizes"
down_revision = "080_attachments_in_db"
branch_labels = None
depends_on = None


def _id():
    return sa.Column("id", UUID(as_uuid=True), primary_key=True)


def _fk(name, target, ondelete=None, nullable=True):
    return sa.Column(name, UUID(as_uuid=True), sa.ForeignKey(target, ondelete=ondelete), nullable=nullable)


def _ts(name="created_at"):
    return sa.Column(name, sa.DateTime(timezone=True), nullable=False, server_default=sa.func.now())


def upgrade() -> None:
    # Vendor address (separate fields), fetched into the manufacturing stages.
    for col, size in (("address_line1", 200), ("address_line2", 200), ("city", 100), ("state", 100), ("pincode", 10)):
        op.add_column("vendors", sa.Column(col, sa.String(size)))

    # Style fabric requirement picks the fabric (by its code), not a batch / SKU.
    op.add_column("style_fabrics", sa.Column("product_id", UUID(as_uuid=True), sa.ForeignKey("products.id", ondelete="SET NULL")))

    # Packing: Sizeable (a different material per size) / Non-sizeable.
    op.add_column("style_packing_materials", sa.Column("category", sa.String(30)))
    op.create_table(
        "style_packing_material_sizes",
        _id(),
        _fk("style_packing_material_id", "style_packing_materials.id", "CASCADE", nullable=False),
        _fk("size_id", "sizes.id", nullable=False),
        _fk("product_id", "products.id", "SET NULL"),
        sa.Column("material_name", sa.String(200), nullable=False),
    )
    op.add_column("lot_packing_materials", sa.Column("size_id", UUID(as_uuid=True), sa.ForeignKey("sizes.id")))

    # Fabric production by stages.
    op.add_column("fabric_productions", sa.Column("style_id", UUID(as_uuid=True), sa.ForeignKey("styles.id", ondelete="SET NULL")))
    op.add_column("fabric_productions", sa.Column("workflow", sa.String(20), nullable=False, server_default="simple"))

    op.create_table(
        "fabric_production_fabrics",
        _id(),
        _fk("production_id", "fabric_productions.id", "CASCADE", nullable=False),
        _fk("style_fabric_id", "style_fabrics.id", "SET NULL"),
        _fk("product_id", "products.id", nullable=False),
        sa.Column("seq", sa.SmallInteger, nullable=False, server_default="1"),
        sa.Column("planned_qty", sa.Numeric(15, 3)),
        sa.Column("gsm", sa.Numeric(8, 2)),
        sa.Column("knit_dia", sa.Numeric(8, 2)),
        sa.Column("finish_dia", sa.Numeric(8, 2)),
        sa.Column("notes", sa.Text),
    )
    op.create_table(
        "fabric_production_po_yarns",
        _id(),
        _fk("production_id", "fabric_productions.id", "CASCADE", nullable=False),
        _fk("purchase_order_id", "purchase_orders.id", nullable=False),
        _fk("po_item_id", "purchase_order_items.id", "SET NULL"),
        _fk("product_id", "products.id", nullable=False),
        _fk("delivered_to_vendor_id", "vendors.id"),
        sa.Column("quantity", sa.Numeric(15, 3), nullable=False),
        sa.Column("unit_cost", sa.Numeric(15, 4), nullable=False),
        sa.Column("total_cost", sa.Numeric(15, 2), nullable=False),
        sa.Column("delivery_date", sa.Date),
        sa.Column("notes", sa.Text),
        _ts(),
    )
    op.create_table(
        "fabric_production_knitting",
        _id(),
        _fk("production_id", "fabric_productions.id", "CASCADE", nullable=False),
        _fk("production_fabric_id", "fabric_production_fabrics.id", "CASCADE", nullable=False),
        _fk("vendor_id", "vendors.id"),
        sa.Column("entry_date", sa.Date, nullable=False),
        sa.Column("texture", sa.String(100)),
        sa.Column("loop_length", sa.String(50)),
        sa.Column("gsm", sa.Numeric(8, 2)),
        sa.Column("dia", sa.Numeric(8, 2)),
        sa.Column("yarn_kg", sa.Numeric(15, 3)),
        sa.Column("greige_kg", sa.Numeric(15, 3), nullable=False),
        sa.Column("rate", sa.Numeric(15, 4)),
        sa.Column("cost", sa.Numeric(15, 2)),
        sa.Column("notes", sa.Text),
        _ts(),
    )
    op.create_table(
        "fabric_production_dyeing_lines",
        _id(),
        _fk("production_id", "fabric_productions.id", "CASCADE", nullable=False),
        _fk("production_fabric_id", "fabric_production_fabrics.id", "CASCADE", nullable=False),
        _fk("colour_id", "colours.id", "SET NULL"),
        sa.Column("colour", sa.String(100), nullable=False),
        sa.Column("dia", sa.Numeric(8, 2)),
        _fk("vendor_id", "vendors.id"),
        sa.Column("sent_date", sa.Date),
        sa.Column("received_date", sa.Date),
        sa.Column("input_kg", sa.Numeric(15, 3), nullable=False),
        sa.Column("output_kg", sa.Numeric(15, 3)),
        sa.Column("rate", sa.Numeric(15, 4)),
        sa.Column("cost", sa.Numeric(15, 2)),
        sa.Column("notes", sa.Text),
        _ts(),
    )
    op.create_table(
        "fabric_production_extra_rolls",
        _id(),
        _fk("production_id", "fabric_productions.id", "CASCADE", nullable=False),
        _fk("dyeing_line_id", "fabric_production_dyeing_lines.id", "CASCADE", nullable=False),
        _fk("product_id", "products.id", nullable=False),
        _fk("variant_id", "product_variants.id"),
        _fk("inventory_lot_id", "inventory_lots.id"),
        _fk("warehouse_id", "warehouses.id", nullable=False),
        _fk("unit_id", "units.id", nullable=False),
        sa.Column("quantity", sa.Numeric(15, 3), nullable=False),
        sa.Column("unit_cost", sa.Numeric(15, 4), nullable=False),
        sa.Column("total_cost", sa.Numeric(15, 2), nullable=False),
        _fk("inv_transaction_id", "inventory_transactions.id"),
        sa.Column("issue_date", sa.Date, nullable=False),
        _ts(),
    )
    op.create_table(
        "fabric_production_compacting",
        _id(),
        _fk("production_id", "fabric_productions.id", "CASCADE", nullable=False),
        _fk("dyeing_line_id", "fabric_production_dyeing_lines.id", "CASCADE", nullable=False),
        _fk("vendor_id", "vendors.id"),
        sa.Column("sent_date", sa.Date),
        sa.Column("received_date", sa.Date),
        sa.Column("sent_kg", sa.Numeric(15, 3), nullable=False),
        sa.Column("received_kg", sa.Numeric(15, 3)),
        sa.Column("rate", sa.Numeric(15, 4)),
        sa.Column("cost", sa.Numeric(15, 2)),
        sa.Column("notes", sa.Text),
        _ts(),
    )
    op.create_table(
        "fabric_production_receipts",
        _id(),
        _fk("company_id", "companies.id", nullable=False),
        _fk("production_id", "fabric_productions.id", "CASCADE", nullable=False),
        sa.Column("grn_number", sa.String(30), nullable=False),
        sa.Column("receipt_date", sa.Date, nullable=False),
        _fk("warehouse_id", "warehouses.id", nullable=False),
        sa.Column("notes", sa.Text),
        _ts(),
        _fk("created_by", "users.id"),
    )
    op.create_table(
        "fabric_production_receipt_lines",
        _id(),
        _fk("receipt_id", "fabric_production_receipts.id", "CASCADE", nullable=False),
        _fk("dyeing_line_id", "fabric_production_dyeing_lines.id", nullable=False, ondelete=None),
        _fk("product_id", "products.id", nullable=False),
        _fk("variant_id", "product_variants.id"),
        sa.Column("received_kg", sa.Numeric(15, 3), nullable=False),
        sa.Column("yarn_cost", sa.Numeric(15, 2), nullable=False),
        sa.Column("knitting_cost", sa.Numeric(15, 2), nullable=False),
        sa.Column("dyeing_cost", sa.Numeric(15, 2), nullable=False),
        sa.Column("extra_roll_cost", sa.Numeric(15, 2), nullable=False),
        sa.Column("compacting_cost", sa.Numeric(15, 2), nullable=False),
        sa.Column("total_cost", sa.Numeric(15, 2), nullable=False),
        sa.Column("unit_cost", sa.Numeric(15, 4), nullable=False),
        _fk("inventory_lot_id", "inventory_lots.id"),
        _fk("inv_transaction_id", "inventory_transactions.id"),
    )
    op.create_index("uq_fp_receipt_line_dyeing", "fabric_production_receipt_lines", ["dyeing_line_id"], unique=True)
    op.create_index("ix_fp_receipts_company_grn", "fabric_production_receipts", ["company_id", "grn_number"], unique=True)


def downgrade() -> None:
    op.drop_index("ix_fp_receipts_company_grn", "fabric_production_receipts")
    op.drop_index("uq_fp_receipt_line_dyeing", "fabric_production_receipt_lines")
    for t in ("fabric_production_receipt_lines", "fabric_production_receipts", "fabric_production_compacting",
              "fabric_production_extra_rolls", "fabric_production_dyeing_lines", "fabric_production_knitting",
              "fabric_production_po_yarns", "fabric_production_fabrics"):
        op.drop_table(t)
    op.drop_column("fabric_productions", "workflow")
    op.drop_column("fabric_productions", "style_id")
    op.drop_column("lot_packing_materials", "size_id")
    op.drop_table("style_packing_material_sizes")
    op.drop_column("style_packing_materials", "category")
    op.drop_column("style_fabrics", "product_id")
    for col in ("pincode", "state", "city", "address_line2", "address_line1"):
        op.drop_column("vendors", col)
