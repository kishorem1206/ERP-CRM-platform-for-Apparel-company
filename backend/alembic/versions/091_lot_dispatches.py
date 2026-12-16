"""lot_dispatches / lot_dispatch_lines: "send early" from a production lot.

Some SKUs of a lot can be sent to a customer before the rest are finished.
Each line is received as lot output and issued straight out of stock, with
the price per piece it was sold at (used for the lot's ROI). New tables
only; nothing existing changes. Both get the tenant_isolation policy.

Revision ID: 091_lot_dispatches
Revises: 090_dyeing_status
"""
import sqlalchemy as sa
from alembic import op

revision = "091_lot_dispatches"
down_revision = "090_dyeing_status"
branch_labels = None
depends_on = None

ROLE = "erp_app"
POLICY = "tenant_isolation"
TABLES = ("lot_dispatches", "lot_dispatch_lines")


def upgrade() -> None:
    op.create_table(
        "lot_dispatches",
        sa.Column("id", sa.UUID(), primary_key=True),
        sa.Column("company_id", sa.UUID(), sa.ForeignKey("companies.id"), nullable=False),
        sa.Column("production_lot_id", sa.UUID(), sa.ForeignKey("production_lots.id"), nullable=False),
        sa.Column("dispatch_number", sa.String(50), nullable=False),
        sa.Column("dispatch_date", sa.Date(), nullable=False),
        sa.Column("customer_id", sa.UUID(), sa.ForeignKey("customers.id"), nullable=False),
        sa.Column("warehouse_id", sa.UUID(), sa.ForeignKey("warehouses.id"), nullable=False),
        sa.Column("notes", sa.Text()),
        sa.Column("created_at", sa.DateTime(timezone=True)),
        sa.Column("created_by", sa.UUID(), sa.ForeignKey("users.id")),
    )
    op.create_index("ix_lot_dispatches_company_id", "lot_dispatches", ["company_id"])
    op.create_index("ix_lot_dispatches_lot", "lot_dispatches", ["production_lot_id"])
    op.create_index("uq_lot_dispatches_number", "lot_dispatches", ["company_id", "dispatch_number"], unique=True)
    op.create_table(
        "lot_dispatch_lines",
        sa.Column("id", sa.UUID(), primary_key=True),
        sa.Column("company_id", sa.UUID(), sa.ForeignKey("companies.id"), nullable=False),
        sa.Column("dispatch_id", sa.UUID(), sa.ForeignKey("lot_dispatches.id", ondelete="CASCADE"), nullable=False),
        sa.Column("production_output_id", sa.UUID(), sa.ForeignKey("production_outputs.id"), nullable=False),
        sa.Column("product_id", sa.UUID(), sa.ForeignKey("products.id"), nullable=False),
        sa.Column("variant_id", sa.UUID(), sa.ForeignKey("product_variants.id")),
        sa.Column("quantity", sa.Numeric(15, 4), nullable=False),
        sa.Column("selling_price", sa.Numeric(15, 2), nullable=False),
        sa.Column("inv_transaction_id", sa.UUID(), sa.ForeignKey("inventory_transactions.id")),
    )
    op.create_index("ix_lot_dispatch_lines_company_id", "lot_dispatch_lines", ["company_id"])
    op.create_index("ix_lot_dispatch_lines_dispatch", "lot_dispatch_lines", ["dispatch_id"])
    op.create_index("ix_lot_dispatch_lines_output", "lot_dispatch_lines", ["production_output_id"])

    for t in TABLES:
        op.execute(f"""
        DO $$
        BEGIN
          IF EXISTS (SELECT 1 FROM pg_roles WHERE rolname = '{ROLE}') THEN
            EXECUTE 'GRANT SELECT, INSERT, UPDATE, DELETE ON {t} TO {ROLE}';
          END IF;
          ALTER TABLE {t} ENABLE ROW LEVEL SECURITY;
          DROP POLICY IF EXISTS {POLICY} ON {t};
          IF EXISTS (SELECT 1 FROM pg_roles WHERE rolname = '{ROLE}') THEN
            CREATE POLICY {POLICY} ON {t} TO {ROLE}
              USING (company_id = NULLIF(current_setting('app.company_id', true), '')::uuid)
              WITH CHECK (company_id = NULLIF(current_setting('app.company_id', true), '')::uuid);
          END IF;
        END $$;
        """)


def downgrade() -> None:
    op.drop_table("lot_dispatch_lines")
    op.drop_table("lot_dispatches")
