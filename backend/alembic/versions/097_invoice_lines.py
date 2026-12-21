"""Invoices from packing lists: an invoice keeps its own lines and other
entries, and can bill several packing lists (bundles) of one customer.

- invoice_items: what an invoice bills, one row per packing list line, with
  the rate, the line discount %, its share of the order form's and the
  invoice's other entries, and the tax. Gets the tenant_isolation policy.
- invoice_charges: an invoice's other entries (named % or fixed discounts or
  charges, e.g. the open discount). Gets the tenant_isolation policy.
- deliveries.invoice_id: the invoice that bills a packing list.
- invoices: source ('order' | 'challan' | 'packing_lists'), ship-to, agent,
  transport, destination, tax type, LR no./date/amount, bundles and total
  weight.

Adds only; existing rows are unchanged (their source is worked out from what
they bill).

Revision ID: 097_invoice_lines
Revises: 096_packing_lists
"""
import sqlalchemy as sa
from alembic import op

revision = "097_invoice_lines"
down_revision = "096_packing_lists"
branch_labels = None
depends_on = None

ROLE = "erp_app"
POLICY = "tenant_isolation"


def _rls(table: str) -> None:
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


def upgrade() -> None:
    op.create_table(
        "invoice_items",
        sa.Column("id", sa.UUID(), primary_key=True),
        sa.Column("company_id", sa.UUID(), sa.ForeignKey("companies.id"), nullable=False),
        sa.Column("invoice_id", sa.UUID(), sa.ForeignKey("invoices.id", ondelete="CASCADE"), nullable=False),
        sa.Column("line_no", sa.SmallInteger(), nullable=False, server_default="0"),
        sa.Column("delivery_id", sa.UUID(), sa.ForeignKey("deliveries.id")),
        sa.Column("delivery_item_id", sa.UUID(), sa.ForeignKey("delivery_items.id")),
        sa.Column("so_item_id", sa.UUID(), sa.ForeignKey("sales_order_items.id")),
        sa.Column("product_id", sa.UUID(), sa.ForeignKey("products.id"), nullable=False),
        sa.Column("variant_id", sa.UUID(), sa.ForeignKey("product_variants.id")),
        sa.Column("unit_id", sa.UUID(), sa.ForeignKey("units.id"), nullable=False),
        sa.Column("hsn_code", sa.String(8)),
        sa.Column("quantity", sa.Numeric(15, 4), nullable=False),
        sa.Column("unit_price", sa.Numeric(15, 2), nullable=False),
        sa.Column("gross_amount", sa.Numeric(15, 2), nullable=False, server_default="0"),
        # The order form's discounts carried over (its line discount and its
        # share of the order's other entries), pro rata to the quantity billed.
        sa.Column("order_discount_amount", sa.Numeric(15, 2), nullable=False, server_default="0"),
        sa.Column("discount_pct", sa.Numeric(5, 2), nullable=False, server_default="0"),
        sa.Column("discount_amount", sa.Numeric(15, 2), nullable=False, server_default="0"),
        # This line's share of the invoice's own other entries.
        sa.Column("charge_share_amount", sa.Numeric(15, 2), nullable=False, server_default="0"),
        sa.Column("taxable_amount", sa.Numeric(15, 2), nullable=False, server_default="0"),
        sa.Column("gst_rate", sa.Numeric(5, 2), nullable=False, server_default="0"),
        sa.Column("cgst_amount", sa.Numeric(15, 2), nullable=False, server_default="0"),
        sa.Column("sgst_amount", sa.Numeric(15, 2), nullable=False, server_default="0"),
        sa.Column("igst_amount", sa.Numeric(15, 2), nullable=False, server_default="0"),
        sa.Column("total_amount", sa.Numeric(15, 2), nullable=False, server_default="0"),
        sa.Column("is_free", sa.Boolean(), nullable=False, server_default=sa.false()),
        sa.CheckConstraint("discount_pct >= 0 AND discount_pct <= 100", name="ck_invoice_items_discount_pct"),
    )
    op.create_index("ix_invoice_items_company_id", "invoice_items", ["company_id"])
    op.create_index("ix_invoice_items_invoice", "invoice_items", ["invoice_id"])
    op.create_index("ix_invoice_items_delivery_item", "invoice_items", ["delivery_item_id"])
    op.create_index("ix_invoice_items_so_item", "invoice_items", ["so_item_id"])
    _rls("invoice_items")

    op.create_table(
        "invoice_charges",
        sa.Column("id", sa.UUID(), primary_key=True),
        sa.Column("company_id", sa.UUID(), sa.ForeignKey("companies.id"), nullable=False),
        sa.Column("invoice_id", sa.UUID(), sa.ForeignKey("invoices.id", ondelete="CASCADE"), nullable=False),
        sa.Column("seq", sa.SmallInteger(), nullable=False, server_default="0"),
        sa.Column("name", sa.String(100), nullable=False),
        sa.Column("kind", sa.String(10), nullable=False, server_default="discount"),
        sa.Column("pct", sa.Numeric(5, 2)),
        sa.Column("amount", sa.Numeric(15, 2)),
        sa.Column("applied_amount", sa.Numeric(15, 2), nullable=False, server_default="0"),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False, server_default=sa.func.now()),
        sa.CheckConstraint("kind IN ('discount', 'charge')", name="ck_invoice_charges_kind"),
    )
    op.create_index("ix_invoice_charges_company_id", "invoice_charges", ["company_id"])
    op.create_index("ix_invoice_charges_invoice", "invoice_charges", ["invoice_id"])
    _rls("invoice_charges")

    op.add_column("deliveries", sa.Column("invoice_id", sa.UUID(), sa.ForeignKey("invoices.id", ondelete="SET NULL")))
    op.create_index("ix_deliveries_invoice", "deliveries", ["invoice_id"])

    op.add_column("invoices", sa.Column("source", sa.String(20)))
    op.add_column("invoices", sa.Column(
        "ship_to_address_id", sa.UUID(), sa.ForeignKey("customer_addresses.id", ondelete="SET NULL")))
    op.add_column("invoices", sa.Column("agent_id", sa.UUID(), sa.ForeignKey("users.id")))
    op.add_column("invoices", sa.Column("transport_name", sa.String(150)))
    op.add_column("invoices", sa.Column("destination", sa.String(150)))
    op.add_column("invoices", sa.Column("intrastate", sa.Boolean()))
    op.add_column("invoices", sa.Column("lr_number", sa.String(100)))
    op.add_column("invoices", sa.Column("lr_date", sa.Date()))
    op.add_column("invoices", sa.Column("lr_amount", sa.Numeric(15, 2)))
    op.add_column("invoices", sa.Column("vehicle_number", sa.String(30)))
    op.add_column("invoices", sa.Column("bundles", sa.Integer()))
    op.add_column("invoices", sa.Column("total_weight_kg", sa.Numeric(10, 3)))
    op.add_column("invoices", sa.Column("total_qty", sa.Numeric(15, 4)))
    op.execute("""
        UPDATE invoices SET source = CASE WHEN delivery_id IS NOT NULL THEN 'challan' ELSE 'order' END
        WHERE source IS NULL
    """)


def downgrade() -> None:
    for col in ("total_qty", "total_weight_kg", "bundles", "vehicle_number", "lr_amount", "lr_date", "lr_number",
                "intrastate", "destination", "transport_name", "agent_id", "ship_to_address_id", "source"):
        op.drop_column("invoices", col)
    op.drop_index("ix_deliveries_invoice", table_name="deliveries")
    op.drop_column("deliveries", "invoice_id")
    op.drop_table("invoice_charges")
    op.drop_table("invoice_items")
