"""Proforma invoices.

- proforma_invoices: an estimate sent to the buyer after the order form, to
  collect an advance before the goods go. It snapshots the order form's
  totals at issue (subtotal, discount, taxable, GST, round-off, total, qty),
  may ask for an advance, and is issued or cancelled. An order form can
  have several (re-issued after a change). It holds no money itself.
  Gets the tenant_isolation policy.
- payments.proforma_id: an advance receipt recorded against a proforma (it
  also carries the order form, so the final invoice applies it).

Adds only; existing rows are unchanged.

Revision ID: 101_proforma
Revises: 100_returns_by_invoice
"""
import sqlalchemy as sa
from alembic import op

revision = "101_proforma"
down_revision = "100_returns_by_invoice"
branch_labels = None
depends_on = None

ROLE = "erp_app"
POLICY = "tenant_isolation"
TABLE = "proforma_invoices"


def upgrade() -> None:
    money = lambda name: sa.Column(name, sa.Numeric(15, 2), nullable=False, server_default="0")  # noqa: E731
    op.create_table(
        TABLE,
        sa.Column("id", sa.UUID(), primary_key=True),
        sa.Column("company_id", sa.UUID(), sa.ForeignKey("companies.id"), nullable=False),
        sa.Column("proforma_number", sa.String(50), nullable=False),
        sa.Column("sales_order_id", sa.UUID(), sa.ForeignKey("sales_orders.id"), nullable=False),
        sa.Column("customer_id", sa.UUID(), sa.ForeignKey("customers.id"), nullable=False),
        sa.Column("proforma_date", sa.Date(), nullable=False),
        sa.Column("valid_until", sa.Date()),
        money("subtotal"), money("discount_amount"), money("taxable_amount"),
        money("cgst_amount"), money("sgst_amount"), money("igst_amount"),
        money("round_off"), money("total_amount"),
        sa.Column("total_qty", sa.Numeric(15, 4), nullable=False, server_default="0"),
        sa.Column("advance_requested", sa.Numeric(15, 2)),
        sa.Column("notes", sa.Text()),
        sa.Column("status", sa.String(12), nullable=False, server_default="issued"),
        sa.Column("cancelled_at", sa.DateTime(timezone=True)),
        sa.Column("cancel_reason", sa.String(500)),
        sa.Column("created_by", sa.UUID(), sa.ForeignKey("users.id")),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False, server_default=sa.func.now()),
        sa.Column("updated_at", sa.DateTime(timezone=True), nullable=False, server_default=sa.func.now()),
        sa.CheckConstraint("status IN ('issued', 'cancelled')", name="ck_proforma_status"),
        sa.CheckConstraint("advance_requested IS NULL OR advance_requested > 0", name="ck_proforma_advance"),
        sa.CheckConstraint("valid_until IS NULL OR valid_until >= proforma_date", name="ck_proforma_valid"),
    )
    op.create_index("ix_proforma_invoices_company_id", TABLE, ["company_id"])
    op.create_index("ix_proforma_invoices_sales_order_id", TABLE, ["sales_order_id"])
    op.create_index("uq_proforma_invoices_number", TABLE, ["company_id", "proforma_number"], unique=True)
    op.execute(f"""
    DO $$
    BEGIN
      IF EXISTS (SELECT 1 FROM pg_roles WHERE rolname = '{ROLE}') THEN
        EXECUTE 'GRANT SELECT, INSERT, UPDATE, DELETE ON {TABLE} TO {ROLE}';
      END IF;
      ALTER TABLE {TABLE} ENABLE ROW LEVEL SECURITY;
      DROP POLICY IF EXISTS {POLICY} ON {TABLE};
      IF EXISTS (SELECT 1 FROM pg_roles WHERE rolname = '{ROLE}') THEN
        CREATE POLICY {POLICY} ON {TABLE} TO {ROLE}
          USING (company_id = NULLIF(current_setting('app.company_id', true), '')::uuid)
          WITH CHECK (company_id = NULLIF(current_setting('app.company_id', true), '')::uuid);
      END IF;
    END $$;
    """)
    op.add_column("payments", sa.Column(
        "proforma_id", sa.UUID(), sa.ForeignKey("proforma_invoices.id", ondelete="SET NULL")))
    op.create_index("ix_payments_proforma_id", "payments", ["proforma_id"])


def downgrade() -> None:
    op.drop_index("ix_payments_proforma_id", table_name="payments")
    op.drop_column("payments", "proforma_id")
    op.drop_table(TABLE)
