"""Shared HSN codes remember which company added them; default categories get a kind.

1. hsn_codes.added_by_company_id (nullable). HSN codes are one list for every
   company. From now on a company may change or delete only a code it added
   itself, and only while no other company uses it. Existing codes stay NULL,
   so they are read-only for companies.
2. The five default categories every company gets (Yarn, Fabric, Trim,
   Packing Material, Finished Goods) were created without a kind, so they were
   offered as a sub-category under every kind. Give each its kind, only where
   it has none yet.

3. Function hsn_ids_used_by_other_companies(company, ids): which of these HSN
   codes another company's products use. It runs as the table owner, so it
   still answers when row-level security hides other companies' products,
   and it returns only the HSN ids, nothing about the other company.

Additive: one new nullable column and one function; the data change only
fills blank values.

Revision ID: 086_hsn_owner_category_kinds
Revises: 085_company_id_indexes
"""
from alembic import op

revision = "086_hsn_owner_category_kinds"
down_revision = "085_company_id_indexes"
branch_labels = None
depends_on = None

KINDS = {"Yarn": "yarn", "Fabric": "fabric", "Trim": "trim",
         "Packing Material": "packing", "Finished Goods": "finished_good"}


def upgrade():
    op.execute("""
        ALTER TABLE hsn_codes ADD COLUMN IF NOT EXISTS added_by_company_id UUID
            REFERENCES companies(id) ON DELETE SET NULL
    """)
    for name, kind in KINDS.items():
        op.execute(f"UPDATE categories SET product_type = '{kind}' "
                   f"WHERE product_type IS NULL AND name = '{name}'")
    op.execute("""
        CREATE OR REPLACE FUNCTION hsn_ids_used_by_other_companies(company UUID, ids UUID[])
        RETURNS SETOF UUID LANGUAGE sql STABLE SECURITY DEFINER SET search_path = public AS $$
            SELECT DISTINCT p.hsn_id FROM products p
            WHERE p.hsn_id = ANY(ids) AND p.company_id <> company
        $$
    """)


def downgrade():
    # The category kinds are left in place (they were blank before and are correct now).
    op.execute("DROP FUNCTION IF EXISTS hsn_ids_used_by_other_companies(UUID, UUID[])")
    op.execute("ALTER TABLE hsn_codes DROP COLUMN IF EXISTS added_by_company_id")
