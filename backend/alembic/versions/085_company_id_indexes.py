"""Index company_id on the company tables that had no index starting with it.

Every company request filters on company_id (and, with row-level security
on, Postgres adds that filter to every query), so these keep list pages and
lookups from scanning whole tables as companies are added.

Additive: indexes only, no data change. Plain CREATE INDEX (not
CONCURRENTLY) so this runs in the same all-or-nothing transaction as the
other pending migrations; the tables are small, so the write lock is brief.

Revision ID: 085_company_id_indexes
Revises: 084_tenant_rls
"""
from alembic import op

revision = "085_company_id_indexes"
down_revision = "084_tenant_rls"
branch_labels = None
depends_on = None

TABLES = (
    "agent_conversations", "audit_logs", "crm_activities", "crm_follow_up_types",
    "crm_lead_assignment_rules", "crm_lead_types", "crm_pipelines", "file_attachments",
    "internal_workers", "inventory_transactions", "leads", "lot_material_allocations",
    "notifications", "price_history", "production_audit_log", "production_mistake_logs",
    "retail_coupon_redemptions", "retail_loyalty_ledger", "retail_settings_audit",
    "style_images", "style_parts", "styles", "sub_categories", "whatsapp_messages",
    "whatsapp_templates",
)


def upgrade():
    for t in TABLES:
        op.execute(f'CREATE INDEX IF NOT EXISTS "ix_{t}_company_id" ON "{t}" (company_id)')


def downgrade():
    for t in TABLES:
        op.execute(f'DROP INDEX IF EXISTS "ix_{t}_company_id"')
