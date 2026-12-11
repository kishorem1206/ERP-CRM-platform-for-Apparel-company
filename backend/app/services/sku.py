"""SKU naming, kept in one place so every variant gets the same shape.

A SKU names one stockable unit of a product, starting from the product's
name (spaces become dashes):

  finished garment, packed separately   IC-298-XL-White        name-size-colour
  finished garment, packed in boxes     IC-332-45              name-size
  a style part                          IC-298-COLLAR-XL-White name-part-size-colour
  fabric                                30s-VL-S/J-34dia-Grey  name-dia-colour
  grey (undyed) fabric                  30s-VL-S/J-34dia       name-dia

Whether a style packs in boxes is decided by which variants exist (a box
style's variants carry no colour), so the format only ever looks at the
variant's own size / colour / part / dia.
"""
import re
from decimal import Decimal
from uuid import UUID

from sqlalchemy import func, select
from sqlalchemy.ext.asyncio import AsyncSession

from app.models.master import Colour, Product, ProductVariant, Size
from app.models.production import StylePart

SKU_MAX = 100


def _slug(text: str) -> str:
    return re.sub(r"\s+", "-", text.strip())


def dia_label(dia: Decimal | float | str | None) -> str | None:
    if dia is None or dia == "":
        return None
    d = Decimal(str(dia)).normalize()
    return f"{d:f}dia"


def format_sku(
    product_name: str, *, part: str | None = None, size: str | None = None,
    dia: Decimal | None = None, colour: str | None = None,
) -> str:
    bits = [_slug(product_name)]
    if part:
        bits.append(_slug(part).upper())
    if size:
        bits.append(_slug(size))
    if dia is not None:
        bits.append(dia_label(dia))
    if colour:
        bits.append(_slug(colour))
    return "-".join(b for b in bits if b)[:SKU_MAX]


async def build_variant_sku(
    db: AsyncSession, product_name: str, size_id: UUID | None, colour_id: UUID | None,
    style_part_id: UUID | None = None, dia: Decimal | None = None,
) -> str:
    part = size = colour = None
    if style_part_id:
        part = (await db.execute(select(StylePart.name).where(StylePart.id == style_part_id))).scalar_one_or_none()
    if size_id:
        size = (await db.execute(select(Size.name).where(Size.id == size_id))).scalar_one_or_none()
    if colour_id:
        colour = (await db.execute(select(Colour.name).where(Colour.id == colour_id))).scalar_one_or_none()
    return format_sku(product_name, part=part, size=size, dia=dia, colour=colour)


async def refresh_product_skus(db: AsyncSession, product: Product) -> None:
    """Re-derives every variant's SKU from the product's current name, e.g.
    after a rename, so name and SKUs never drift apart."""
    variants = (await db.execute(select(ProductVariant).where(ProductVariant.product_id == product.id))).scalars().all()
    for v in variants:
        v.sku = await build_variant_sku(db, product.name, v.size_id, v.colour_id, v.style_part_id, v.dia)


async def ensure_variant(
    db: AsyncSession, product: Product, *, size_id: UUID | None = None, colour_id: UUID | None = None,
    dia: Decimal | None = None,
) -> ProductVariant:
    """The product's SKU for this size / colour / dia, made if it doesn't exist yet."""
    dia = Decimal(str(dia)) if dia not in (None, "") else None
    q = select(ProductVariant).where(
        ProductVariant.product_id == product.id, ProductVariant.style_part_id.is_(None),
        ProductVariant.size_id.is_(None) if size_id is None else ProductVariant.size_id == size_id,
        ProductVariant.colour_id.is_(None) if colour_id is None else ProductVariant.colour_id == colour_id,
        ProductVariant.dia.is_(None) if dia is None else ProductVariant.dia == dia,
    )
    variant = (await db.execute(q)).scalars().first()
    if variant:
        return variant
    variant = ProductVariant(
        product_id=product.id, size_id=size_id, colour_id=colour_id, dia=dia, is_active=True,
        sku=await build_variant_sku(db, product.name, size_id, colour_id, dia=dia),
    )
    db.add(variant)
    await db.flush()
    return variant


async def refresh_skus_using(
    db: AsyncSession, *, size_id: UUID | None = None, colour_id: UUID | None = None,
    style_part_id: UUID | None = None,
) -> int:
    """After a size, colour or style part is renamed in Masters, rebuild the
    SKUs of the variants that use it, so "2XL" never keeps an "XXL" SKU (and
    two sizes never end up sharing one). Returns how many changed."""
    q = select(ProductVariant, Product.name).join(Product, Product.id == ProductVariant.product_id)
    if size_id:
        q = q.where(ProductVariant.size_id == size_id)
    elif colour_id:
        q = q.where(ProductVariant.colour_id == colour_id)
    elif style_part_id:
        q = q.where(ProductVariant.style_part_id == style_part_id)
    else:
        return 0
    changed = 0
    for v, product_name in (await db.execute(q)).all():
        sku = await build_variant_sku(db, product_name, v.size_id, v.colour_id, v.style_part_id, v.dia)
        if sku != v.sku:
            v.sku = sku
            changed += 1
    return changed


def line_sku(variant_sku: str | None, product_code: str | None) -> str | None:
    """What a line shows as its SKU: the variant's own SKU (size / colour /
    dia), or for a product with no variants (most raw materials) its code."""
    return variant_sku or product_code or None


async def attach_skus(db: AsyncSession, lines) -> None:
    """Fill product_name / product_code / sku on response lines that carry
    product_id (and optionally variant_id), in two queries for the lot.
    Only fields the line's schema declares are set; ones already filled are
    kept."""
    lines = [l for l in lines if getattr(l, "product_id", None)]
    if not lines:
        return
    def uid(v):  # some report rows carry ids as strings
        return v if isinstance(v, UUID) or v is None else UUID(str(v))
    product_ids = {uid(l.product_id) for l in lines}
    variant_ids = {uid(v) for l in lines if (v := getattr(l, "variant_id", None))}
    products = {r.id: r for r in (await db.execute(
        select(Product.id, Product.name, Product.code).where(Product.id.in_(product_ids))
    )).all()}
    variants = dict((await db.execute(
        select(ProductVariant.id, ProductVariant.sku).where(ProductVariant.id.in_(variant_ids))
    )).all()) if variant_ids else {}
    for l in lines:
        p = products.get(uid(l.product_id))
        fields = type(l).model_fields if hasattr(type(l), "model_fields") else {}
        values = {
            "product_name": p.name if p else None,
            "product_code": p.code if p else None,
            "sku": line_sku(variants.get(uid(getattr(l, "variant_id", None))), p.code if p else None),
        }
        for k, v in values.items():
            if k in fields and getattr(l, k, None) in (None, ""):
                setattr(l, k, v)


async def colour_id_for(db: AsyncSession, company_id: UUID, name: str | None) -> UUID | None:
    """The Colour master entry with this name (any case), added if it's new."""
    name = (name or "").strip()
    if not name:
        return None
    found = (await db.execute(
        select(Colour.id).where(Colour.company_id == company_id, func.lower(Colour.name) == name.lower())
    )).scalars().first()
    if found:
        return found
    colour = Colour(company_id=company_id, name=name)
    db.add(colour)
    await db.flush()
    return colour.id
