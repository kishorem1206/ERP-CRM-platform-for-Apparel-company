"""production_stage_sub_processes: a lot stage's own sub-processes (operations).

A lot copies its style's sub-processes onto each stage when it is created, and
they can then be added to, priced, edited or removed on the lot without
touching the style. Each has its band (min / max / planned) and an actual rate
per piece; a rate outside the band carries a reason. When any of a stage's
sub-processes has a rate, the stage's rate per piece is their total.

New table only. Existing lots get a copy of their style's current
sub-processes (no actual rates, so no cost changes). Gets the
tenant_isolation policy.

Revision ID: 093_stage_sub_processes
Revises: 092_grn_gst
"""
import sqlalchemy as sa
from alembic import op

revision = "093_stage_sub_processes"
down_revision = "092_grn_gst"
branch_labels = None
depends_on = None

ROLE = "erp_app"
POLICY = "tenant_isolation"
TABLE = "production_stage_sub_processes"


def upgrade() -> None:
    op.create_table(
        TABLE,
        sa.Column("id", sa.UUID(), primary_key=True),
        sa.Column("company_id", sa.UUID(), sa.ForeignKey("companies.id"), nullable=False),
        sa.Column("production_stage_id", sa.UUID(), sa.ForeignKey("production_stages.id", ondelete="CASCADE"), nullable=False),
        sa.Column("style_sub_process_id", sa.UUID(), sa.ForeignKey("style_sub_processes.id", ondelete="SET NULL")),
        sa.Column("seq", sa.SmallInteger(), nullable=False, server_default="0"),
        sa.Column("name", sa.String(100), nullable=False),
        sa.Column("min_rate", sa.Numeric(15, 2)),
        sa.Column("max_rate", sa.Numeric(15, 2)),
        sa.Column("planned_rate", sa.Numeric(15, 2)),
        sa.Column("rate_per_pc", sa.Numeric(15, 2)),
        sa.Column("rate_reason", sa.Text()),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False, server_default=sa.func.now()),
        sa.Column("updated_at", sa.DateTime(timezone=True), nullable=False, server_default=sa.func.now()),
        sa.Column("created_by", sa.UUID(), sa.ForeignKey("users.id")),
    )
    op.create_index("ix_stage_sub_processes_company_id", TABLE, ["company_id"])
    op.create_index("ix_stage_sub_processes_stage", TABLE, ["production_stage_id"])

    # Existing lots: a copy of their style's sub-processes as they are today, unpriced.
    op.execute(f"""
        INSERT INTO {TABLE} (id, company_id, production_stage_id, style_sub_process_id, seq, name,
                             min_rate, max_rate, planned_rate, created_at, updated_at)
        SELECT gen_random_uuid(), pl.company_id, ps.id, ssp.id, ssp.seq, ssp.name,
               ssp.min_rate, ssp.max_rate, ssp.planned_rate, now(), now()
        FROM production_stages ps
        JOIN production_lots pl ON pl.id = ps.production_lot_id
        JOIN style_sub_processes ssp ON ssp.style_process_id = ps.style_process_id
    """)

    op.execute(f"""
    DO $$
    BEGIN
      IF EXISTS (SELECT 1 FROM pg_roles WHERE rolname = '{ROLE}') THEN
        EXECUTE 'GRANT SELECT, INSERT, UPDATE, DELETE ON {TABLE} TO {ROLE}';
      END IF;
      ALTER TABLE {TABLE} ENABLE ROW LEVEL SECURITY;
      DROP POLICY IF EXISTS {POLICY} ON {TABLE};
      IF EXISTS (SELECT 1 FROM pg_roles WHERE rolname = '{ROLE}') THEN
        CREATE POLICY {POLICY} ON {TABLE} TO {ROLE}
          USING (company_id = NULLIF(current_setting('app.company_id', true), '')::uuid)
          WITH CHECK (company_id = NULLIF(current_setting('app.company_id', true), '')::uuid);
      END IF;
    END $$;
    """)


def downgrade() -> None:
    op.drop_table(TABLE)
