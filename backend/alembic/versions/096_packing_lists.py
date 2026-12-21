"""Packing lists: an order form can be closed with goods still unpacked
("mark the order form completed"), and a packing list carries where the goods
go.

- sales_orders.closed_short_at / close_reason / closed_by: when and why the
  rest of an order form was closed; what is left then no longer counts as
  committed stock or shows for packing.
- deliveries.destination.

Adds only; existing rows are unchanged.

Revision ID: 096_packing_lists
Revises: 095_order_charges
"""
import sqlalchemy as sa
from alembic import op

revision = "096_packing_lists"
down_revision = "095_order_charges"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.add_column("sales_orders", sa.Column("closed_short_at", sa.DateTime(timezone=True)))
    op.add_column("sales_orders", sa.Column("close_reason", sa.String(500)))
    op.add_column("sales_orders", sa.Column("closed_by", sa.UUID(), sa.ForeignKey("users.id")))
    op.add_column("deliveries", sa.Column("destination", sa.String(150)))


def downgrade() -> None:
    op.drop_column("deliveries", "destination")
    op.drop_column("sales_orders", "closed_by")
    op.drop_column("sales_orders", "close_reason")
    op.drop_column("sales_orders", "closed_short_at")
