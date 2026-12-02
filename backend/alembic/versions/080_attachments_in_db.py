"""Attachments can be kept in the database (STORAGE_BACKEND=db, the default),
so they survive redeploys on hosts whose disk is wiped.

Revision ID: 080_attachments_in_db
Revises: 079_fifo_everywhere
"""
import sqlalchemy as sa
from alembic import op

revision = "080_attachments_in_db"
down_revision = "079_fifo_everywhere"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.add_column("file_attachments", sa.Column("data", sa.LargeBinary))


def downgrade() -> None:
    op.drop_column("file_attachments", "data")
