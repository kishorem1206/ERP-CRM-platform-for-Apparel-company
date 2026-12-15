"""production_outputs.cost_is_manual: was the output's unit cost typed in?

Outputs costed automatically (lot cost / first-quality pieces) are re-valued
while their stock is untouched, as more outputs of the lot are recorded.
Outputs with a typed-in cost keep it. Existing rows count as automatic,
because the old form filled the box with the lot's cost per piece.

Revision ID: 088_output_cost_is_manual
Revises: 087_purchase_delete_permission
"""
import sqlalchemy as sa
from alembic import op

revision = "088_output_cost_is_manual"
down_revision = "087_purchase_delete_permission"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.add_column(
        "production_outputs",
        sa.Column("cost_is_manual", sa.Boolean(), nullable=False, server_default=sa.false()),
    )


def downgrade() -> None:
    op.drop_column("production_outputs", "cost_is_manual")
