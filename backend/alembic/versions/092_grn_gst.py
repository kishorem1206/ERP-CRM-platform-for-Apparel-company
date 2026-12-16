"""GRN GST (QA D-209): GRN lines carry a GST rate and a GRN knows whether its
tax is CGST + SGST or IGST, so a GRN's total is taxable + GST like the
vendor's bill.

Additive: two new columns with defaults. They are filled for GRNs that
already carry tax (the imported ones), so editing those keeps their tax:
the line rate is the GRN's tax over its taxable value, and a GRN with IGST
is marked interstate. No existing amount changes.

Revision ID: 092_grn_gst
Revises: 091_lot_dispatches
"""
import sqlalchemy as sa
from alembic import op

revision = "092_grn_gst"
down_revision = "091_lot_dispatches"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.add_column("purchase_entry_items",
                  sa.Column("gst_rate", sa.Numeric(5, 2), nullable=False, server_default="0"))
    op.add_column("purchase_entries",
                  sa.Column("intrastate", sa.Boolean(), nullable=False, server_default=sa.true()))
    op.execute("UPDATE purchase_entries SET intrastate = false WHERE igst_amount > 0")
    op.execute("""
        UPDATE purchase_entry_items i
           SET gst_rate = ROUND((pe.cgst_amount + pe.sgst_amount + pe.igst_amount) * 100 / pe.taxable_amount, 2)
          FROM purchase_entries pe
         WHERE i.purchase_entry_id = pe.id
           AND pe.taxable_amount > 0
           AND pe.cgst_amount + pe.sgst_amount + pe.igst_amount > 0
    """)


def downgrade() -> None:
    op.drop_column("purchase_entries", "intrastate")
    op.drop_column("purchase_entry_items", "gst_rate")
