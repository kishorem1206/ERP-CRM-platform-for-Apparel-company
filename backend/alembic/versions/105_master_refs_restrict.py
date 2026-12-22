"""Masters in use can't be deleted out from under documents (audit D-333..D-335).

These references were ON DELETE SET NULL, so deleting a brand, colour or
process that no product or SKU used (but a style, batch, lot or fabric run
did) succeeded and silently blanked it on those records. They become NO
ACTION: the database refuses, and the master-data delete endpoints already
turn that refusal into "Cannot delete — ... is used" (409).

No data is changed (existing rows already satisfy the keys).

Revision ID: 105_master_refs_restrict
Revises: 104_invoice_buyer_snapshot
"""
from alembic import op

revision = "105_master_refs_restrict"
down_revision = "104_invoice_buyer_snapshot"
branch_labels = None
depends_on = None

REFS = [
    ("styles", "brand_id", "brands"),
    ("inventory_lots", "brand_id", "brands"),
    ("style_fabrics", "colour_id", "colours"),
    ("style_yarns", "colour_id", "colours"),
    ("style_trims", "colour_id", "colours"),
    ("lot_fabrics", "colour_id", "colours"),
    ("lot_yarns", "colour_id", "colours"),
    ("lot_part_colours", "colour_id", "colours"),
    ("fabric_production_dyeing_lines", "colour_id", "colours"),
    ("fabric_production_processes", "process_master_id", "process_masters"),
]


def _swap(on_delete: str) -> None:
    for table, col, target in REFS:
        name = f"{table}_{col}_fkey"
        op.execute(f"ALTER TABLE {table} DROP CONSTRAINT IF EXISTS {name}")
        op.execute(f"ALTER TABLE {table} ADD CONSTRAINT {name} FOREIGN KEY ({col}) REFERENCES {target}(id){on_delete}")


def upgrade() -> None:
    _swap("")


def downgrade() -> None:
    _swap(" ON DELETE SET NULL")
