"""fabric_dyeings: status, so a dyeing can be cancelled and stay on record.

A cancelled dyeing's stock movements are taken back (grey fabric returns,
the colour batches go); the record itself is kept with who cancelled it,
when and why. Existing dyeings are 'done'.

Revision ID: 090_dyeing_status
Revises: 089_inventory_move_perms
"""
import sqlalchemy as sa
from alembic import op

revision = "090_dyeing_status"
down_revision = "089_inventory_move_perms"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.add_column("fabric_dyeings", sa.Column("status", sa.String(20), nullable=False, server_default="done"))
    op.add_column("fabric_dyeings", sa.Column("cancelled_at", sa.DateTime(timezone=True)))
    op.add_column("fabric_dyeings", sa.Column("cancelled_by", sa.UUID(), sa.ForeignKey("users.id")))
    op.add_column("fabric_dyeings", sa.Column("cancel_reason", sa.Text()))
    op.add_column("fabric_dyeings", sa.Column("updated_at", sa.DateTime(timezone=True)))


def downgrade() -> None:
    for col in ("updated_at", "cancel_reason", "cancelled_by", "cancelled_at", "status"):
        op.drop_column("fabric_dyeings", col)
