"""E-way bills for invoices.

- eway_bills: one row per e-way bill made for an invoice: its number, date
  and validity, the provider that made it ('sample' for the built-in sample
  provider, 'nic' for the government portal), the transport details sent
  (distance, mode, vehicle, transporter, transport document), the request
  and the response as sent and received, and when and why it was cancelled.
  An invoice has at most one live (generated) e-way bill. Gets the
  tenant_isolation policy.

Adds only; existing rows are unchanged.

Revision ID: 099_eway_bills
Revises: 098_bank_accounts
"""
import sqlalchemy as sa
from sqlalchemy.dialects import postgresql
from alembic import op

revision = "099_eway_bills"
down_revision = "098_bank_accounts"
branch_labels = None
depends_on = None

ROLE = "erp_app"
POLICY = "tenant_isolation"
TABLE = "eway_bills"


def upgrade() -> None:
    op.create_table(
        TABLE,
        sa.Column("id", sa.UUID(), primary_key=True),
        sa.Column("company_id", sa.UUID(), sa.ForeignKey("companies.id"), nullable=False),
        sa.Column("invoice_id", sa.UUID(), sa.ForeignKey("invoices.id", ondelete="CASCADE"), nullable=False),
        sa.Column("ewb_no", sa.String(12), nullable=False),
        sa.Column("ewb_date", sa.DateTime(timezone=True), nullable=False),
        sa.Column("valid_upto", sa.DateTime(timezone=True)),
        sa.Column("status", sa.String(12), nullable=False, server_default="generated"),
        sa.Column("provider", sa.String(10), nullable=False),
        sa.Column("distance_km", sa.Integer(), nullable=False),
        sa.Column("trans_mode", sa.String(5), nullable=False, server_default="road"),
        sa.Column("vehicle_no", sa.String(20)),
        sa.Column("vehicle_type", sa.String(10)),
        sa.Column("transporter_id", sa.String(15)),
        sa.Column("transporter_name", sa.String(100)),
        sa.Column("trans_doc_no", sa.String(15)),
        sa.Column("trans_doc_date", sa.Date()),
        sa.Column("request_json", postgresql.JSONB()),
        sa.Column("response_json", postgresql.JSONB()),
        sa.Column("cancelled_at", sa.DateTime(timezone=True)),
        sa.Column("cancel_reason", sa.String(30)),
        sa.Column("cancel_remark", sa.String(50)),
        sa.Column("created_by", sa.UUID(), sa.ForeignKey("users.id")),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False, server_default=sa.func.now()),
        sa.Column("updated_at", sa.DateTime(timezone=True), nullable=False, server_default=sa.func.now()),
        sa.CheckConstraint("status IN ('generated', 'cancelled')", name="ck_eway_bills_status"),
        sa.CheckConstraint("provider IN ('sample', 'nic')", name="ck_eway_bills_provider"),
        sa.CheckConstraint("trans_mode IN ('road', 'rail', 'air', 'ship')", name="ck_eway_bills_mode"),
        sa.CheckConstraint("distance_km BETWEEN 1 AND 4000", name="ck_eway_bills_distance"),
    )
    op.create_index("ix_eway_bills_company_id", TABLE, ["company_id"])
    op.create_index("ix_eway_bills_invoice_id", TABLE, ["invoice_id"])
    # One live e-way bill per invoice; numbers are unique per provider.
    op.create_index("uq_eway_bills_live", TABLE, ["invoice_id"], unique=True,
                    postgresql_where=sa.text("status = 'generated'"))
    op.create_index("uq_eway_bills_number", TABLE, ["company_id", "provider", "ewb_no"], unique=True)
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
    op.drop_table(TABLE)
