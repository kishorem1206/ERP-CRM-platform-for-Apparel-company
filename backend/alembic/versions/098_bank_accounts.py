"""Company bank and cash accounts, and invoice terms.

- company_bank_accounts: the company's own bank accounts (bank, branch,
  account no., IFSC) and cash accounts. The default account shown on the tax
  invoice is printed in its bank block; receipts and payments name the
  account the money went into or came from. Gets the tenant_isolation policy.
  Every existing company gets a "Cash" account.
- companies.invoice_terms: the terms printed at the foot of a tax invoice.

Adds only; existing rows are unchanged.

Revision ID: 098_bank_accounts
Revises: 097_invoice_lines
"""
import sqlalchemy as sa
from alembic import op

revision = "098_bank_accounts"
down_revision = "097_invoice_lines"
branch_labels = None
depends_on = None

ROLE = "erp_app"
POLICY = "tenant_isolation"
TABLE = "company_bank_accounts"


def upgrade() -> None:
    op.create_table(
        TABLE,
        sa.Column("id", sa.UUID(), primary_key=True),
        sa.Column("company_id", sa.UUID(), sa.ForeignKey("companies.id"), nullable=False),
        sa.Column("name", sa.String(100), nullable=False),
        sa.Column("kind", sa.String(10), nullable=False, server_default="bank"),
        sa.Column("bank_name", sa.String(150)),
        sa.Column("branch", sa.String(150)),
        sa.Column("account_number", sa.String(34)),
        sa.Column("ifsc", sa.String(11)),
        sa.Column("account_holder", sa.String(200)),
        sa.Column("is_default", sa.Boolean(), nullable=False, server_default=sa.false()),
        sa.Column("show_on_invoice", sa.Boolean(), nullable=False, server_default=sa.true()),
        sa.Column("is_active", sa.Boolean(), nullable=False, server_default=sa.true()),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False, server_default=sa.func.now()),
        sa.Column("updated_at", sa.DateTime(timezone=True), nullable=False, server_default=sa.func.now()),
        sa.CheckConstraint("kind IN ('bank', 'cash')", name="ck_company_bank_accounts_kind"),
    )
    op.create_index("ix_company_bank_accounts_company_id", TABLE, ["company_id"])
    op.create_index("uq_company_bank_accounts_name", TABLE, ["company_id", sa.text("lower(name)")], unique=True)
    # One default bank account per company (the one printed on invoices).
    op.create_index("uq_company_bank_accounts_default", TABLE, ["company_id"], unique=True,
                    postgresql_where=sa.text("is_default AND is_active"))
    op.execute(f"""
        INSERT INTO {TABLE} (id, company_id, name, kind, show_on_invoice)
        SELECT gen_random_uuid(), c.id, 'Cash', 'cash', false FROM companies c
        WHERE NOT EXISTS (SELECT 1 FROM {TABLE} b WHERE b.company_id = c.id AND lower(b.name) = 'cash')
    """)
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
    op.add_column("companies", sa.Column("invoice_terms", sa.Text()))


def downgrade() -> None:
    op.drop_column("companies", "invoice_terms")
    op.drop_table(TABLE)
