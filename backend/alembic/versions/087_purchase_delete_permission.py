"""purchase.delete: deleting a PO or a GRN that nothing depends on yet.

Granted to the Administrator role only; other roles can be given it from
Roles & Permissions.

Revision ID: 087_purchase_delete_permission
Revises: 086_hsn_owner_category_kinds
"""
from alembic import op

revision = "087_purchase_delete_permission"
down_revision = "086_hsn_owner_category_kinds"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.execute("INSERT INTO permissions (id, code) VALUES (gen_random_uuid(), 'purchase.delete') ON CONFLICT DO NOTHING")
    op.execute("""
        INSERT INTO role_permissions (role_id, permission_id)
        SELECT r.id, p.id FROM roles r CROSS JOIN permissions p
        WHERE r.name = 'Administrator' AND p.code = 'purchase.delete'
        ON CONFLICT DO NOTHING
    """)


def downgrade() -> None:
    op.execute("DELETE FROM role_permissions WHERE permission_id IN (SELECT id FROM permissions WHERE code = 'purchase.delete')")
    op.execute("DELETE FROM permissions WHERE code = 'purchase.delete'")
