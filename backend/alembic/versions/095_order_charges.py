"""Order form: other entries (order-level discounts and charges), advance
receipts linked to the order form, and round-off on invoices.

- sales_order_charges: named % or fixed discounts / charges on an order form,
  optionally a retail coupon; each keeps the amount it came to. Gets the
  tenant_isolation policy.
- payments.sales_order_id: an advance received against an order form.
- invoices.round_off: the rounding to the rupee carried from the order form.

Adds only; existing rows are unchanged (round_off 0, no order link).

Revision ID: 095_order_charges
Revises: 094_order_booking_form
"""
import sqlalchemy as sa
from alembic import op

revision = "095_order_charges"
down_revision = "094_order_booking_form"
branch_labels = None
depends_on = None

ROLE = "erp_app"
POLICY = "tenant_isolation"
TABLE = "sales_order_charges"


def upgrade() -> None:
    op.create_table(
        TABLE,
        sa.Column("id", sa.UUID(), primary_key=True),
        sa.Column("company_id", sa.UUID(), sa.ForeignKey("companies.id"), nullable=False),
        sa.Column("sales_order_id", sa.UUID(), sa.ForeignKey("sales_orders.id", ondelete="CASCADE"), nullable=False),
        sa.Column("seq", sa.SmallInteger(), nullable=False, server_default="0"),
        sa.Column("name", sa.String(100), nullable=False),
        sa.Column("kind", sa.String(10), nullable=False, server_default="discount"),
        sa.Column("pct", sa.Numeric(5, 2)),
        sa.Column("amount", sa.Numeric(15, 2)),
        sa.Column("applied_amount", sa.Numeric(15, 2), nullable=False, server_default="0"),
        sa.Column("coupon_id", sa.UUID(), sa.ForeignKey("retail_coupons.id", ondelete="SET NULL")),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False, server_default=sa.func.now()),
        sa.CheckConstraint("kind IN ('discount', 'charge')", name="ck_sales_order_charges_kind"),
    )
    op.create_index("ix_sales_order_charges_company_id", TABLE, ["company_id"])
    op.create_index("ix_sales_order_charges_order", TABLE, ["sales_order_id"])
    op.create_index("ix_sales_order_charges_coupon", TABLE, ["coupon_id"])

    op.add_column("payments", sa.Column(
        "sales_order_id", sa.UUID(), sa.ForeignKey("sales_orders.id", ondelete="SET NULL"), nullable=True))
    op.create_index("ix_payments_sales_order", "payments", ["sales_order_id"])
    op.add_column("invoices", sa.Column("round_off", sa.Numeric(15, 2), nullable=False, server_default="0"))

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


def downgrade() -> None:
    op.drop_column("invoices", "round_off")
    op.drop_index("ix_payments_sales_order", table_name="payments")
    op.drop_column("payments", "sales_order_id")
    op.drop_table(TABLE)
