"""SKU naming, fabric dyeing, style images, material kinds on categories.

- product_variants.dia: fabric SKUs carry their diameter (30s-VL-S/J-34dia-Grey).
- Duplicate variants (same product + size + colour + part + dia) are merged
  into one, moving every reference onto the one kept. They came from the
  start-up seed re-inserting its demo variants on every boot: the old unique
  index ignored rows whose colour was empty. The new index treats empty as a
  value, so a repeat can't be stored again.
- Every SKU is rewritten to the new format: product name, then part, size,
  dia and full colour name (IC-298-XL-White, IC-332-45, 30s-VL-S/J-34dia-Grey).
- categories.product_type: which material kind a category belongs to, so the
  product form only offers matching sub-categories. Filled from the products
  already using each category; garment trim types are added as trim
  categories so trims can be grouped and picked by type.
- style_images: product photos and size-chart pictures for a style.
- fabric_dyeings / fabric_dyeing_lines: grey fabric dyed into colours.

Revision ID: 077_sku_dyeing_style_images
Revises: 076_retail_credit_returns
"""
import re
import uuid
from decimal import Decimal

import sqlalchemy as sa
from alembic import op
from sqlalchemy.dialects.postgresql import UUID

revision = "077_sku_dyeing_style_images"
down_revision = "076_retail_credit_returns"
branch_labels = None
depends_on = None

ZERO = "00000000-0000-0000-0000-000000000000"
TRIM_TYPES = [
    "Elastic", "Thread / Cone", "Button", "Zipper", "Label", "Tag", "Tape", "Drawcord",
    "Lace", "Interlining", "Velcro", "Snap / Rivet / Eyelet", "Patch / Badge", "Piping",
]


def _slug(text: str) -> str:
    return re.sub(r"\s+", "-", text.strip())


def _sku(name, part, size, dia, colour) -> str:
    bits = [_slug(name)]
    if part:
        bits.append(_slug(part).upper())
    if size:
        bits.append(_slug(size))
    if dia is not None:
        bits.append(f"{Decimal(str(dia)).normalize():f}dia")
    if colour:
        bits.append(_slug(colour))
    return "-".join(b for b in bits if b)[:100]


def upgrade() -> None:
    conn = op.get_bind()

    # ── Variants: dia, merge duplicates, stricter uniqueness, new SKUs ──────
    op.add_column("product_variants", sa.Column("dia", sa.Numeric(8, 2)))

    refs = conn.execute(sa.text("""
        SELECT c.conrelid::regclass::text AS tbl, a.attname AS col
        FROM pg_constraint c
        JOIN pg_attribute a ON a.attrelid = c.conrelid AND a.attnum = ANY(c.conkey)
        WHERE c.confrelid = 'product_variants'::regclass AND c.contype = 'f'
    """)).fetchall()

    groups = conn.execute(sa.text(f"""
        SELECT array_agg(id::text ORDER BY id) AS ids
        FROM product_variants
        GROUP BY product_id, COALESCE(size_id, '{ZERO}'), COALESCE(colour_id, '{ZERO}'),
                 COALESCE(style_part_id, '{ZERO}'), COALESCE(dia, -1)
        HAVING count(*) > 1
    """)).fetchall()
    used: set[str] = set()
    if groups:
        for tbl, col in refs:
            used.update(r[0] for r in conn.execute(
                sa.text(f'SELECT DISTINCT "{col}"::text FROM {tbl} WHERE "{col}" IS NOT NULL')).fetchall())
    for (ids,) in groups:
        # Keep the variant that's already in use, if any, else the first.
        used_here = [v for v in ids if v in used]
        keep = used_here[0] if used_here else ids[0]
        drop = [v for v in ids if v != keep]
        for tbl, col in refs:
            conn.execute(
                sa.text(f'UPDATE {tbl} SET "{col}" = CAST(:keep AS uuid) WHERE "{col}" = ANY(CAST(:drop AS uuid[]))'),
                {"keep": keep, "drop": drop},
            )
        conn.execute(sa.text("DELETE FROM product_variants WHERE id = ANY(CAST(:drop AS uuid[]))"), {"drop": drop})

    op.execute("DROP INDEX IF EXISTS ux_product_variants_product_colour_size_part")
    op.execute(f"""
        CREATE UNIQUE INDEX ux_product_variants_dims ON product_variants (
            product_id, COALESCE(size_id, '{ZERO}'), COALESCE(colour_id, '{ZERO}'),
            COALESCE(style_part_id, '{ZERO}'), COALESCE(dia, -1))
    """)

    rows = conn.execute(sa.text("""
        SELECT v.id, p.name, sp.name AS part, s.name AS size, v.dia, c.name AS colour
        FROM product_variants v
        JOIN products p ON p.id = v.product_id
        LEFT JOIN style_parts sp ON sp.id = v.style_part_id
        LEFT JOIN sizes s ON s.id = v.size_id
        LEFT JOIN colours c ON c.id = v.colour_id
    """)).fetchall()
    for r in rows:
        conn.execute(sa.text("UPDATE product_variants SET sku = :sku WHERE id = :id"),
                     {"sku": _sku(r.name, r.part, r.size, r.dia, r.colour), "id": r.id})

    # ── Categories carry a material kind ────────────────────────────────────
    op.add_column("categories", sa.Column("product_type", sa.String(30)))
    op.execute("""
        UPDATE categories c SET product_type = t.product_type
        FROM (SELECT category_id, min(product_type) AS product_type
              FROM products WHERE category_id IS NOT NULL
              GROUP BY category_id HAVING count(DISTINCT product_type) = 1) t
        WHERE t.category_id = c.id
    """)
    companies = [r[0] for r in conn.execute(sa.text("SELECT id FROM companies")).fetchall()]
    for company_id in companies:
        for name in TRIM_TYPES:
            conn.execute(sa.text("""
                INSERT INTO categories (id, company_id, name, product_type)
                SELECT CAST(:id AS uuid), CAST(:c AS uuid), CAST(:n AS varchar), 'trim'
                WHERE NOT EXISTS (SELECT 1 FROM categories WHERE company_id = CAST(:c AS uuid) AND lower(name) = lower(CAST(:n AS varchar)))
            """), {"id": uuid.uuid4(), "c": company_id, "n": name})

    # ── Style images ────────────────────────────────────────────────────────
    op.create_table(
        "style_images",
        sa.Column("id", UUID(as_uuid=True), primary_key=True),
        sa.Column("company_id", UUID(as_uuid=True), sa.ForeignKey("companies.id"), nullable=False),
        sa.Column("style_id", UUID(as_uuid=True), sa.ForeignKey("styles.id", ondelete="CASCADE"), nullable=False),
        sa.Column("kind", sa.String(20), nullable=False),
        sa.Column("file_name", sa.String(300), nullable=False),
        sa.Column("mime_type", sa.String(100), nullable=False),
        sa.Column("file_size", sa.Integer, nullable=False),
        sa.Column("width", sa.Integer),
        sa.Column("height", sa.Integer),
        sa.Column("data", sa.LargeBinary, nullable=False),
        sa.Column("sort_order", sa.SmallInteger, nullable=False, server_default="0"),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("created_by", UUID(as_uuid=True), sa.ForeignKey("users.id")),
    )
    op.create_index("ix_style_images_style", "style_images", ["style_id", "kind", "sort_order"])

    # ── Fabric dyeing ───────────────────────────────────────────────────────
    op.create_table(
        "fabric_dyeings",
        sa.Column("id", UUID(as_uuid=True), primary_key=True),
        sa.Column("company_id", UUID(as_uuid=True), sa.ForeignKey("companies.id"), nullable=False),
        sa.Column("dyeing_number", sa.String(30), nullable=False),
        sa.Column("dyeing_date", sa.Date, nullable=False),
        sa.Column("product_id", UUID(as_uuid=True), sa.ForeignKey("products.id"), nullable=False),
        sa.Column("from_variant_id", UUID(as_uuid=True), sa.ForeignKey("product_variants.id")),
        sa.Column("warehouse_id", UUID(as_uuid=True), sa.ForeignKey("warehouses.id"), nullable=False),
        sa.Column("vendor_id", UUID(as_uuid=True), sa.ForeignKey("vendors.id")),
        sa.Column("input_qty", sa.Numeric(15, 3), nullable=False),
        sa.Column("output_qty", sa.Numeric(15, 3), nullable=False),
        sa.Column("grey_cost", sa.Numeric(15, 2), nullable=False, server_default="0"),
        sa.Column("rate_per_kg", sa.Numeric(15, 2)),
        sa.Column("dyeing_charge", sa.Numeric(15, 2), nullable=False, server_default="0"),
        sa.Column("notes", sa.Text),
        sa.Column("created_at", sa.DateTime(timezone=True), server_default=sa.func.now(), nullable=False),
        sa.Column("created_by", UUID(as_uuid=True), sa.ForeignKey("users.id")),
        sa.UniqueConstraint("company_id", "dyeing_number", name="uq_fabric_dyeings_number"),
    )
    op.create_table(
        "fabric_dyeing_lines",
        sa.Column("id", UUID(as_uuid=True), primary_key=True),
        sa.Column("dyeing_id", UUID(as_uuid=True), sa.ForeignKey("fabric_dyeings.id", ondelete="CASCADE"), nullable=False),
        sa.Column("colour_id", UUID(as_uuid=True), sa.ForeignKey("colours.id"), nullable=False),
        sa.Column("variant_id", UUID(as_uuid=True), sa.ForeignKey("product_variants.id"), nullable=False),
        sa.Column("quantity", sa.Numeric(15, 3), nullable=False),
        sa.Column("unit_cost", sa.Numeric(15, 4), nullable=False, server_default="0"),
    )


def downgrade() -> None:
    op.drop_table("fabric_dyeing_lines")
    op.drop_table("fabric_dyeings")
    op.drop_index("ix_style_images_style", table_name="style_images")
    op.drop_table("style_images")
    op.drop_column("categories", "product_type")
    op.execute("DROP INDEX IF EXISTS ux_product_variants_dims")
    op.execute(f"""
        CREATE UNIQUE INDEX ux_product_variants_product_colour_size_part ON product_variants (
            product_id, colour_id, size_id, COALESCE(style_part_id, '{ZERO}'))
    """)
    op.drop_column("product_variants", "dia")
    # Merged duplicates and rewritten SKUs are not restored.
