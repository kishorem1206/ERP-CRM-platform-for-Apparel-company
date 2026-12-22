"""New documents must not use masters that have been switched off.

The screens already leave inactive customers, vendors, warehouses and
products out of their dropdowns; these checks make the API refuse them too
(buyer order import, scripts, an old browser tab). Existing documents that
already point at a master keep working: only new references are checked.

A product, SKU or warehouse id that isn't the company's at all is refused
here too, rather than failing on the foreign key as a server error (D-340).
"""
from collections.abc import Iterable
from uuid import UUID

from sqlalchemy import select

from app.domain.business_rules import BusinessRulesError
from app.models.master import Product, ProductVariant, Warehouse
from app.models.purchase import Vendor
from app.models.sales import Customer


async def require_active(
    db,
    company_id: UUID,
    *,
    customer_id: UUID | None = None,
    vendor_id: UUID | None = None,
    warehouse_ids: Iterable[UUID | None] = (),
    product_ids: Iterable[UUID | None] = (),
    variant_ids: Iterable[UUID | None] = (),
) -> None:
    if customer_id:
        row = (await db.execute(select(Customer.legal_name, Customer.is_active).where(
            Customer.id == customer_id, Customer.company_id == company_id))).first()
        if row and not row.is_active:
            raise BusinessRulesError(
                "INACTIVE_CUSTOMER", f"{row.legal_name} is switched off. Switch the customer back on to book new documents for them.")
    if vendor_id:
        row = (await db.execute(select(Vendor.name, Vendor.is_active).where(
            Vendor.id == vendor_id, Vendor.company_id == company_id))).first()
        if row and not row.is_active:
            raise BusinessRulesError(
                "INACTIVE_VENDOR", f"{row.name} is switched off. Switch the vendor back on to raise new documents for them.")
    wids = {w for w in warehouse_ids if w}
    if wids:
        found = set((await db.execute(select(Warehouse.id).where(
            Warehouse.id.in_(wids), Warehouse.company_id == company_id))).scalars().all())
        if wids - found:
            raise BusinessRulesError("WAREHOUSE_NOT_FOUND", "That warehouse doesn't exist.")
        row = (await db.execute(select(Warehouse.name).where(
            Warehouse.id.in_(wids), Warehouse.company_id == company_id, Warehouse.is_active.is_(False)))).first()
        if row:
            raise BusinessRulesError("INACTIVE_WAREHOUSE", f"Warehouse {row.name} is switched off.")
    pids = {p for p in product_ids if p}
    if pids:
        found = set((await db.execute(select(Product.id).where(
            Product.id.in_(pids), Product.company_id == company_id))).scalars().all())
        if pids - found:
            raise BusinessRulesError("PRODUCT_NOT_FOUND", "A product on this document doesn't exist.")
        row = (await db.execute(select(Product.name).where(
            Product.id.in_(pids), Product.company_id == company_id, Product.is_active.is_(False)))).first()
        if row:
            raise BusinessRulesError("INACTIVE_PRODUCT", f"{row.name} is switched off, so it can't go on a new document.")
    vids = {v for v in variant_ids if v}
    if vids:
        found = set((await db.execute(select(ProductVariant.id).join(Product, Product.id == ProductVariant.product_id).where(
            ProductVariant.id.in_(vids), Product.company_id == company_id))).scalars().all())
        if vids - found:
            raise BusinessRulesError("SKU_NOT_FOUND", "A SKU on this document doesn't exist.")
        row = (await db.execute(select(ProductVariant.sku).join(Product, Product.id == ProductVariant.product_id).where(
            ProductVariant.id.in_(vids), Product.company_id == company_id, ProductVariant.is_active.is_(False)))).first()
        if row:
            raise BusinessRulesError("INACTIVE_SKU", f"SKU {row.sku} is switched off, so it can't go on a new document.")


async def require_known(db, company_id: UUID, *, product_ids: Iterable[UUID | None] = (),
                        variant_ids: Iterable[UUID | None] = ()) -> None:
    """Only that the products and SKUs are the company's (switched-off ones
    pass): for receipts, which may still come in for a product switched off."""
    pids = {p for p in product_ids if p}
    if pids and pids - set((await db.execute(select(Product.id).where(
            Product.id.in_(pids), Product.company_id == company_id))).scalars().all()):
        raise BusinessRulesError("PRODUCT_NOT_FOUND", "A product on this document doesn't exist.")
    vids = {v for v in variant_ids if v}
    if vids and vids - set((await db.execute(select(ProductVariant.id).join(Product, Product.id == ProductVariant.product_id).where(
            ProductVariant.id.in_(vids), Product.company_id == company_id))).scalars().all()):
        raise BusinessRulesError("SKU_NOT_FOUND", "A SKU on this document doesn't exist.")
