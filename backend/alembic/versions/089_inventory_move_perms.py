"""Stock movements check their own permission: inventory.receive (stock in),
inventory.issue (stock out), inventory.transfer and inventory.adjust, instead
of the one inventory.create for all four.

So nobody loses access, every role that has inventory.create today is given
all four. Roles & Permissions can then take any of them away. inventory.create
stays for dyeing.

Revision ID: 089_inventory_move_perms
Revises: 088_output_cost_is_manual
"""
from alembic import op

revision = "089_inventory_move_perms"
down_revision = "088_output_cost_is_manual"
branch_labels = None
depends_on = None

CODES = ("inventory.receive", "inventory.issue", "inventory.transfer", "inventory.adjust")


def upgrade() -> None:
    for code in CODES:
        op.execute(f"INSERT INTO permissions (id, code) VALUES (gen_random_uuid(), '{code}') ON CONFLICT DO NOTHING")
    codes = ", ".join(f"'{c}'" for c in CODES)
    op.execute(f"""
        INSERT INTO role_permissions (role_id, permission_id)
        SELECT rp.role_id, p.id
        FROM role_permissions rp
        JOIN permissions c ON c.id = rp.permission_id AND c.code = 'inventory.create'
        CROSS JOIN permissions p
        WHERE p.code IN ({codes})
        ON CONFLICT DO NOTHING
    """)


def downgrade() -> None:
    # The grants are left in place: they can't be told apart from ones made by hand.
    pass
