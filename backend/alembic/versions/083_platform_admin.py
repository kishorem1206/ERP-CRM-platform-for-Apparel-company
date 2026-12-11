"""Platform Admin: the Platform Owner's own login, sessions and audit log;
forced password change for a new Company Admin; company suspension details.

Additive only: new tables and new nullable/defaulted columns.

Revision ID: 083_platform_admin
Revises: 082_company_status_email_unique
"""
import sqlalchemy as sa
from alembic import op
from sqlalchemy.dialects.postgresql import JSONB, UUID

revision = "083_platform_admin"
down_revision = "082_company_status_email_unique"
branch_labels = None
depends_on = None


def upgrade():
    op.create_table(
        "platform_admins",
        sa.Column("id", UUID(as_uuid=True), primary_key=True),
        sa.Column("email", sa.String(200), nullable=False),
        sa.Column("hashed_password", sa.String(200), nullable=False),
        sa.Column("full_name", sa.String(200)),
        sa.Column("is_active", sa.Boolean, nullable=False, server_default=sa.true()),
        sa.Column("failed_login_count", sa.SmallInteger, nullable=False, server_default="0"),
        sa.Column("locked_until", sa.DateTime(timezone=True)),
        sa.Column("totp_secret", sa.String(64)),
        sa.Column("totp_enabled", sa.Boolean, nullable=False, server_default=sa.false()),
        sa.Column("last_login_at", sa.DateTime(timezone=True)),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False, server_default=sa.func.now()),
        sa.Column("updated_at", sa.DateTime(timezone=True), nullable=False, server_default=sa.func.now()),
    )
    op.create_index("uq_platform_admins_email_lower", "platform_admins", [sa.text("lower(email)")], unique=True)

    op.create_table(
        "platform_sessions",
        sa.Column("id", UUID(as_uuid=True), primary_key=True),
        sa.Column("admin_id", UUID(as_uuid=True), sa.ForeignKey("platform_admins.id", ondelete="CASCADE"), nullable=False),
        sa.Column("expires_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("revoked_at", sa.DateTime(timezone=True)),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False, server_default=sa.func.now()),
    )
    op.create_index("idx_platform_sessions_admin", "platform_sessions", ["admin_id"])

    op.create_table(
        "platform_audit_log",
        sa.Column("id", UUID(as_uuid=True), primary_key=True),
        sa.Column("admin_id", UUID(as_uuid=True), sa.ForeignKey("platform_admins.id", ondelete="SET NULL")),
        sa.Column("action", sa.String(50), nullable=False),
        sa.Column("company_id", UUID(as_uuid=True), sa.ForeignKey("companies.id", ondelete="SET NULL")),
        sa.Column("detail", JSONB),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False, server_default=sa.func.now()),
    )
    op.create_index("idx_platform_audit_company", "platform_audit_log", ["company_id", "created_at"])

    op.add_column("users", sa.Column("must_change_password", sa.Boolean, nullable=False, server_default=sa.false()))
    op.add_column("companies", sa.Column("suspended_at", sa.DateTime(timezone=True)))
    op.add_column("companies", sa.Column(
        "created_by_platform_admin_id", UUID(as_uuid=True),
        sa.ForeignKey("platform_admins.id", ondelete="SET NULL")))


def downgrade():
    op.drop_column("companies", "created_by_platform_admin_id")
    op.drop_column("companies", "suspended_at")
    op.drop_column("users", "must_change_password")
    op.drop_index("idx_platform_audit_company", table_name="platform_audit_log")
    op.drop_table("platform_audit_log")
    op.drop_index("idx_platform_sessions_admin", table_name="platform_sessions")
    op.drop_table("platform_sessions")
    op.drop_index("uq_platform_admins_email_lower", table_name="platform_admins")
    op.drop_table("platform_admins")
