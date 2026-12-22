"""Invoices keep the buyer's details as issued (audit H5).

invoices.buyer_snapshot: the billed-to and shipped-to blocks (name, GSTIN,
phone, address, state) and place of supply when the invoice was created.
The print uses it, so renaming a customer or changing its GSTIN or address
no longer changes invoices already issued. Existing invoices have none and
keep printing the customer's current details.

Adds one nullable column; no data is changed.

Revision ID: 104_invoice_buyer_snapshot
Revises: 103_price_list_refs
"""
import sqlalchemy as sa
from alembic import op
from sqlalchemy.dialects.postgresql import JSONB

revision = "104_invoice_buyer_snapshot"
down_revision = "103_price_list_refs"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.add_column("invoices", sa.Column("buyer_snapshot", JSONB))


def downgrade() -> None:
    op.drop_column("invoices", "buyer_snapshot")
