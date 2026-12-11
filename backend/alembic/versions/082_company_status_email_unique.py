"""Company status, and one login per email across the whole platform.

- companies.status: 'active' (default, so every existing company keeps
  working) or 'suspended'.
- A unique index on lower(email) for users. Before creating it the migration
  counts emails that differ only by case/spaces; if any exist it stops with a
  clear error and changes nothing (the whole migration is one transaction).

Additive only: the existing (company_id, email) constraint is kept, no rows
are rewritten.

Revision ID: 082_company_status_email_unique
Revises: 081_fabric_stages_packing_sizes
"""
import sqlalchemy as sa
from alembic import op

revision = "082_company_status_email_unique"
down_revision = "081_fabric_stages_packing_sizes"
branch_labels = None
depends_on = None


def upgrade():
    dupes = op.get_bind().execute(sa.text(
        "SELECT count(*) FROM (SELECT lower(trim(email)) FROM users "
        "GROUP BY 1 HAVING count(*) > 1) d"
    )).scalar()
    if dupes:
        raise RuntimeError(
            f"{dupes} email address(es) are used by more than one user (ignoring case). "
            "Resolve them before running this migration; nothing was changed."
        )
    op.add_column("companies", sa.Column(
        "status", sa.String(20), nullable=False, server_default="active"))
    op.create_check_constraint(
        "ck_companies_status", "companies", "status IN ('active', 'suspended')")
    op.create_index(
        "uq_users_email_lower", "users", [sa.text("lower(email)")], unique=True)


def downgrade():
    op.drop_index("uq_users_email_lower", table_name="users")
    op.drop_constraint("ck_companies_status", "companies", type_="check")
    op.drop_column("companies", "status")
