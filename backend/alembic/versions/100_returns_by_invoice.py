"""Sales returns against an invoice, with their credit note.

- sales_returns.invoice_id: the invoice the goods were billed on.
- sales_return_items.invoice_item_id: the invoice line returned, and the
  value credited for it (taxable_amount, cgst_amount, sgst_amount,
  igst_amount): its share of that line.
- credit_notes.sales_return_id: the return a credit note was raised for.
- credit_notes.round_off: the invoice's round-off, carried by the return that
  takes back the last of its goods, so the credits come to the invoice exactly.
- credit_notes.applied_amount: how much of the note reduced its invoice's
  balance; the rest is credit on the customer's account. Left empty on older
  notes (all of a note against an invoice reduced it).

Adds only; existing rows are unchanged.

Revision ID: 100_returns_by_invoice
Revises: 099_eway_bills
"""
import sqlalchemy as sa
from alembic import op

revision = "100_returns_by_invoice"
down_revision = "099_eway_bills"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.add_column("sales_returns", sa.Column("invoice_id", sa.UUID(), sa.ForeignKey("invoices.id")))
    op.create_index("ix_sales_returns_invoice_id", "sales_returns", ["invoice_id"])
    op.add_column("sales_return_items", sa.Column("invoice_item_id", sa.UUID(), sa.ForeignKey("invoice_items.id")))
    op.create_index("ix_sales_return_items_invoice_item_id", "sales_return_items", ["invoice_item_id"])
    for col in ("taxable_amount", "cgst_amount", "sgst_amount", "igst_amount"):
        op.add_column("sales_return_items", sa.Column(col, sa.Numeric(15, 2)))
    op.add_column("credit_notes", sa.Column("sales_return_id", sa.UUID(), sa.ForeignKey("sales_returns.id")))
    op.create_index("ix_credit_notes_sales_return_id", "credit_notes", ["sales_return_id"])
    op.add_column("credit_notes", sa.Column("round_off", sa.Numeric(15, 2), nullable=False, server_default="0"))
    op.add_column("credit_notes", sa.Column("applied_amount", sa.Numeric(15, 2)))


def downgrade() -> None:
    op.drop_column("credit_notes", "applied_amount")
    op.drop_column("credit_notes", "round_off")
    op.drop_index("ix_credit_notes_sales_return_id", "credit_notes")
    op.drop_column("credit_notes", "sales_return_id")
    for col in ("igst_amount", "sgst_amount", "cgst_amount", "taxable_amount"):
        op.drop_column("sales_return_items", col)
    op.drop_index("ix_sales_return_items_invoice_item_id", "sales_return_items")
    op.drop_column("sales_return_items", "invoice_item_id")
    op.drop_index("ix_sales_returns_invoice_id", "sales_returns")
    op.drop_column("sales_returns", "invoice_id")
