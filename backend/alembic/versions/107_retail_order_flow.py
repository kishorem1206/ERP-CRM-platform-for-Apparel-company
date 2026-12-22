"""Retail order flow: Order Form → Packing List → Invoice.

- retail_orders / retail_order_items: a retail customer's order, priced like
  a counter bill (MRP incl. GST, retail discount limits). Lines track what
  has been packed (packed_qty).
- retail_order_advances: money taken on an order before it is invoiced
  (receipt series RA). Moved onto the invoice as payments when billed.
- retail_packing_lists / retail_packing_items: goods packed against an
  order; stock leaves the retail warehouse here (FIFO), each line keeping
  its stock entry and cost. invoice_id is set once billed.
- retail_invoice_items.packing_item_id: an invoice line billed from a
  packing list (its stock already left at packing).

Company tables get the tenant_isolation policy. Adds only; existing rows
are unchanged.

Revision ID: 107_retail_order_flow
Revises: 106_audit_data_corrections
"""
import sqlalchemy as sa
from alembic import op

revision = "107_retail_order_flow"
down_revision = "106_audit_data_corrections"
branch_labels = None
depends_on = None

ROLE = "erp_app"
POLICY = "tenant_isolation"


def _money(name: str, nullable: bool = True):
    return sa.Column(name, sa.Numeric(15, 2), nullable=nullable, server_default="0")


def _line_columns():
    """The columns of a retail line (models.retail._LineMixin)."""
    return [
        sa.Column("product_id", sa.UUID(), sa.ForeignKey("products.id"), nullable=False),
        sa.Column("variant_id", sa.UUID(), sa.ForeignKey("product_variants.id")),
        sa.Column("description", sa.String(300), nullable=False),
        sa.Column("hsn_code", sa.String(8)),
        sa.Column("quantity", sa.Numeric(12, 3), nullable=False),
        sa.Column("unit_price", sa.Numeric(15, 2), nullable=False),
        sa.Column("gross_amount", sa.Numeric(15, 2), nullable=False),
        sa.Column("item_discount_pct", sa.Numeric(5, 2), server_default="0"),
        _money("discount_amount"),
        sa.Column("gst_rate", sa.Numeric(5, 2), server_default="0"),
        sa.Column("taxable_amount", sa.Numeric(15, 2), nullable=False),
        _money("cgst_amount"), _money("sgst_amount"),
        sa.Column("net_amount", sa.Numeric(15, 2), nullable=False),
        sa.Column("sort_order", sa.Integer(), server_default="0"),
    ]


def _totals_columns():
    """models.retail._TotalsMixin."""
    return [
        sa.Column("bill_discount_pct", sa.Numeric(5, 2), server_default="0"),
        _money("gross_amount"), _money("discount_amount"), _money("taxable_amount"),
        _money("cgst_amount"), _money("sgst_amount"),
        sa.Column("round_off", sa.Numeric(6, 2), server_default="0"),
        _money("total_amount"),
        sa.Column("discount_approved_by", sa.UUID(), sa.ForeignKey("users.id")),
        sa.Column("notes", sa.Text()),
    ]


def _isolate(table: str) -> None:
    op.execute(f"""
    DO $$
    BEGIN
      IF EXISTS (SELECT 1 FROM pg_roles WHERE rolname = '{ROLE}') THEN
        EXECUTE 'GRANT SELECT, INSERT, UPDATE, DELETE ON {table} TO {ROLE}';
      END IF;
      ALTER TABLE {table} ENABLE ROW LEVEL SECURITY;
      DROP POLICY IF EXISTS {POLICY} ON {table};
      IF EXISTS (SELECT 1 FROM pg_roles WHERE rolname = '{ROLE}') THEN
        CREATE POLICY {POLICY} ON {table} TO {ROLE}
          USING (company_id = NULLIF(current_setting('app.company_id', true), '')::uuid)
          WITH CHECK (company_id = NULLIF(current_setting('app.company_id', true), '')::uuid);
      END IF;
    END $$;
    """)


def _grant(table: str) -> None:
    """Line tables have no company of their own (they follow their header)."""
    op.execute(f"""
    DO $$
    BEGIN
      IF EXISTS (SELECT 1 FROM pg_roles WHERE rolname = '{ROLE}') THEN
        EXECUTE 'GRANT SELECT, INSERT, UPDATE, DELETE ON {table} TO {ROLE}';
      END IF;
    END $$;
    """)


def upgrade() -> None:
    op.create_table(
        "retail_orders",
        sa.Column("id", sa.UUID(), primary_key=True),
        sa.Column("company_id", sa.UUID(), sa.ForeignKey("companies.id"), nullable=False),
        sa.Column("order_number", sa.String(30), nullable=False),
        sa.Column("client_ref", sa.String(64)),
        sa.Column("customer_id", sa.UUID(), sa.ForeignKey("retail_customers.id"), nullable=False),
        sa.Column("order_date", sa.Date(), nullable=False),
        sa.Column("due_date", sa.Date()),
        sa.Column("status", sa.String(20), nullable=False, server_default="open"),
        sa.Column("ship_to", sa.Text()),
        sa.Column("transport_name", sa.String(150)),
        sa.Column("destination", sa.String(150)),
        sa.Column("closed_short_at", sa.DateTime(timezone=True)),
        sa.Column("closed_short_reason", sa.Text()),
        sa.Column("cancelled_at", sa.DateTime(timezone=True)),
        sa.Column("cancel_reason", sa.Text()),
        *_totals_columns(),
        sa.Column("created_by", sa.UUID(), sa.ForeignKey("users.id")),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False, server_default=sa.func.now()),
        sa.Column("updated_at", sa.DateTime(timezone=True)),
        sa.UniqueConstraint("company_id", "order_number", name="uq_retail_orders_number"),
        sa.UniqueConstraint("company_id", "client_ref", name="uq_retail_orders_client_ref"),
        sa.CheckConstraint("status IN ('open', 'partial', 'completed', 'cancelled')", name="ck_retail_orders_status"),
        sa.CheckConstraint("due_date IS NULL OR due_date >= order_date", name="ck_retail_orders_due"),
    )
    op.create_index("ix_retail_orders_company_id", "retail_orders", ["company_id"])
    op.create_index("ix_retail_orders_customer_id", "retail_orders", ["customer_id"])
    _isolate("retail_orders")

    op.create_table(
        "retail_order_items",
        sa.Column("id", sa.UUID(), primary_key=True),
        sa.Column("order_id", sa.UUID(), sa.ForeignKey("retail_orders.id", ondelete="CASCADE"), nullable=False),
        *_line_columns(),
        sa.Column("packed_qty", sa.Numeric(12, 3), nullable=False, server_default="0"),
        sa.CheckConstraint("quantity > 0", name="ck_retail_order_items_qty"),
        sa.CheckConstraint("packed_qty >= 0", name="ck_retail_order_items_packed"),
    )
    op.create_index("ix_retail_order_items_order_id", "retail_order_items", ["order_id"])
    _grant("retail_order_items")

    op.create_table(
        "retail_order_advances",
        sa.Column("id", sa.UUID(), primary_key=True),
        sa.Column("company_id", sa.UUID(), sa.ForeignKey("companies.id"), nullable=False),
        sa.Column("order_id", sa.UUID(), sa.ForeignKey("retail_orders.id"), nullable=False),
        sa.Column("receipt_number", sa.String(30), nullable=False),
        sa.Column("client_ref", sa.String(64)),
        sa.Column("advance_date", sa.Date(), nullable=False),
        sa.Column("amount", sa.Numeric(15, 2), nullable=False),
        _money("applied_amount", nullable=False), _money("refunded_amount", nullable=False),
        sa.Column("refund_mode", sa.String(20)),
        sa.Column("mode", sa.String(20), nullable=False, server_default="cash"),
        sa.Column("reference", sa.String(100)),
        sa.Column("status", sa.String(20), nullable=False, server_default="active"),
        sa.Column("cancelled_at", sa.DateTime(timezone=True)),
        sa.Column("cancel_reason", sa.Text()),
        sa.Column("created_by", sa.UUID(), sa.ForeignKey("users.id")),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False, server_default=sa.func.now()),
        sa.UniqueConstraint("company_id", "receipt_number", name="uq_retail_order_advances_number"),
        sa.UniqueConstraint("company_id", "client_ref", name="uq_retail_order_advances_client_ref"),
        sa.CheckConstraint("amount > 0", name="ck_retail_order_advances_amount"),
        sa.CheckConstraint("applied_amount + refunded_amount <= amount", name="ck_retail_order_advances_used"),
        sa.CheckConstraint("status IN ('active', 'cancelled')", name="ck_retail_order_advances_status"),
    )
    op.create_index("ix_retail_order_advances_order_id", "retail_order_advances", ["order_id"])
    _isolate("retail_order_advances")

    op.create_table(
        "retail_packing_lists",
        sa.Column("id", sa.UUID(), primary_key=True),
        sa.Column("company_id", sa.UUID(), sa.ForeignKey("companies.id"), nullable=False),
        sa.Column("packing_number", sa.String(30), nullable=False),
        sa.Column("client_ref", sa.String(64)),
        sa.Column("order_id", sa.UUID(), sa.ForeignKey("retail_orders.id"), nullable=False),
        sa.Column("customer_id", sa.UUID(), sa.ForeignKey("retail_customers.id"), nullable=False),
        sa.Column("packing_date", sa.Date(), nullable=False),
        sa.Column("warehouse_id", sa.UUID(), sa.ForeignKey("warehouses.id"), nullable=False),
        sa.Column("status", sa.String(20), nullable=False, server_default="packed"),
        sa.Column("box_count", sa.Integer()),
        sa.Column("transporter", sa.String(150)),
        sa.Column("lr_number", sa.String(60)),
        sa.Column("vehicle_number", sa.String(30)),
        sa.Column("destination", sa.String(150)),
        sa.Column("notes", sa.Text()),
        sa.Column("invoice_id", sa.UUID(), sa.ForeignKey("retail_invoices.id")),
        sa.Column("cancelled_at", sa.DateTime(timezone=True)),
        sa.Column("cancel_reason", sa.Text()),
        sa.Column("created_by", sa.UUID(), sa.ForeignKey("users.id")),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False, server_default=sa.func.now()),
        sa.UniqueConstraint("company_id", "packing_number", name="uq_retail_packing_lists_number"),
        sa.UniqueConstraint("company_id", "client_ref", name="uq_retail_packing_lists_client_ref"),
        sa.CheckConstraint("status IN ('packed', 'invoiced', 'cancelled')", name="ck_retail_packing_lists_status"),
        sa.CheckConstraint("box_count IS NULL OR box_count >= 0", name="ck_retail_packing_lists_boxes"),
    )
    op.create_index("ix_retail_packing_lists_company_id", "retail_packing_lists", ["company_id"])
    op.create_index("ix_retail_packing_lists_order_id", "retail_packing_lists", ["order_id"])
    op.create_index("ix_retail_packing_lists_invoice_id", "retail_packing_lists", ["invoice_id"])
    _isolate("retail_packing_lists")

    op.create_table(
        "retail_packing_items",
        sa.Column("id", sa.UUID(), primary_key=True),
        sa.Column("packing_list_id", sa.UUID(), sa.ForeignKey("retail_packing_lists.id", ondelete="CASCADE"), nullable=False),
        sa.Column("order_item_id", sa.UUID(), sa.ForeignKey("retail_order_items.id"), nullable=False),
        sa.Column("product_id", sa.UUID(), sa.ForeignKey("products.id"), nullable=False),
        sa.Column("variant_id", sa.UUID(), sa.ForeignKey("product_variants.id")),
        sa.Column("description", sa.String(300), nullable=False),
        sa.Column("quantity", sa.Numeric(12, 3), nullable=False),
        sa.Column("boxes", sa.Numeric(10, 2)),
        sa.Column("unit_id", sa.UUID(), sa.ForeignKey("units.id")),
        sa.Column("unit_cost", sa.Numeric(15, 4), server_default="0"),
        sa.Column("inv_transaction_id", sa.UUID(), sa.ForeignKey("inventory_transactions.id")),
        sa.Column("sort_order", sa.Integer(), server_default="0"),
        sa.CheckConstraint("quantity > 0", name="ck_retail_packing_items_qty"),
    )
    op.create_index("ix_retail_packing_items_list_id", "retail_packing_items", ["packing_list_id"])
    op.create_index("ix_retail_packing_items_order_item_id", "retail_packing_items", ["order_item_id"])
    _grant("retail_packing_items")

    op.add_column("retail_invoice_items", sa.Column(
        "packing_item_id", sa.UUID(), sa.ForeignKey("retail_packing_items.id")))
    op.create_index("ix_retail_invoice_items_packing_item_id", "retail_invoice_items", ["packing_item_id"])


def downgrade() -> None:
    op.drop_index("ix_retail_invoice_items_packing_item_id", table_name="retail_invoice_items")
    op.drop_column("retail_invoice_items", "packing_item_id")
    op.drop_table("retail_packing_items")
    op.drop_table("retail_packing_lists")
    op.drop_table("retail_order_advances")
    op.drop_table("retail_order_items")
    op.drop_table("retail_orders")
