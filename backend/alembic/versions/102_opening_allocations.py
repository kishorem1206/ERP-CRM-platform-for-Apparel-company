"""Bill to Bill and Voucher: opening balances, settlement discounts, accounts.

- payment_allocations / vendor_payment_allocations: a line now settles either
  a bill (invoice / GRN, as before: kind 'bill') or the party's opening
  balance (kind 'opening', no bill). Each line can also carry a settlement
  discount ("Credit/Dis") given on that bill, raised as a credit note (or a
  debit note from a vendor) without GST.
- vendors.payable_opening_balance: what was owed to the vendor when the
  books were started here (customers already have
  receivable_opening_balance).
- payments.bank_account_id / vendor_payments.bank_account_id: the bank or
  cash account the money came into / went out of (Settings → Company).
- credit_notes.payment_id / debit_notes.vendor_payment_id: the receipt or
  payment a settlement discount was given with.

Adds only (two columns become optional); existing rows are unchanged and
read as kind 'bill'.

Revision ID: 102_opening_allocations
Revises: 101_proforma
"""
import sqlalchemy as sa
from alembic import op

revision = "102_opening_allocations"
down_revision = "101_proforma"
branch_labels = None
depends_on = None


def upgrade() -> None:
    for table, bill in (("payment_allocations", "invoice_id"), ("vendor_payment_allocations", "purchase_entry_id")):
        op.alter_column(table, bill, nullable=True)
        op.add_column(table, sa.Column("kind", sa.String(10), nullable=False, server_default="bill"))
        op.add_column(table, sa.Column("discount_amount", sa.Numeric(15, 2), nullable=False, server_default="0"))
        op.create_check_constraint(f"ck_{table}_kind", table, "kind IN ('bill', 'opening')")
        op.create_check_constraint(
            f"ck_{table}_target", table,
            f"(kind = 'bill' AND {bill} IS NOT NULL) OR (kind = 'opening' AND {bill} IS NULL AND discount_amount = 0)")
        # New rows only (NOT VALID): a few older rows hold a negative amount
        # from before amounts were checked, and are left as they are.
        op.execute(f"ALTER TABLE {table} ADD CONSTRAINT ck_{table}_amounts "
                   "CHECK (allocated_amount >= 0 AND discount_amount >= 0) NOT VALID")
    op.add_column("vendors", sa.Column("payable_opening_balance", sa.Numeric(15, 2), nullable=False, server_default="0"))
    for table in ("payments", "vendor_payments"):
        op.add_column(table, sa.Column(
            "bank_account_id", sa.UUID(), sa.ForeignKey("company_bank_accounts.id", ondelete="SET NULL")))
        op.create_index(f"ix_{table}_bank_account_id", table, ["bank_account_id"])
    op.add_column("credit_notes", sa.Column("payment_id", sa.UUID(), sa.ForeignKey("payments.id", ondelete="SET NULL")))
    op.add_column("debit_notes", sa.Column(
        "vendor_payment_id", sa.UUID(), sa.ForeignKey("vendor_payments.id", ondelete="SET NULL")))


def downgrade() -> None:
    op.drop_column("debit_notes", "vendor_payment_id")
    op.drop_column("credit_notes", "payment_id")
    for table in ("payments", "vendor_payments"):
        op.drop_index(f"ix_{table}_bank_account_id", table_name=table)
        op.drop_column(table, "bank_account_id")
    op.drop_column("vendors", "payable_opening_balance")
    for table, bill in (("payment_allocations", "invoice_id"), ("vendor_payment_allocations", "purchase_entry_id")):
        op.drop_constraint(f"ck_{table}_amounts", table)
        op.drop_constraint(f"ck_{table}_target", table)
        op.drop_constraint(f"ck_{table}_kind", table)
        op.drop_column(table, "discount_amount")
        op.drop_column(table, "kind")
        op.alter_column(table, bill, nullable=False)
