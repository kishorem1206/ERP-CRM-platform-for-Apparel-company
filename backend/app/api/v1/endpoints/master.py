"""Master data reference endpoints — categories, sizes, colours, units, warehouses, HSN."""
from datetime import datetime, timezone
from decimal import Decimal
from uuid import UUID

from fastapi import APIRouter, HTTPException
from pydantic import BaseModel, Field, field_validator
from sqlalchemy import func, select, text
from sqlalchemy.exc import IntegrityError

from app.services.sku import refresh_skus_using
from app.utils.search import like_contains
from app.api.v1.deps import AuthUser, DBSession
from app.models.master import Brand, Category, SubCategory, Colour, Size, Unit, HsnCode, Warehouse
from app.models.production import ProcessMaster, StylePart
from app.schemas.base import ApiResponse
from app.schemas.product import (
    BrandOut, CategoryOut, SizeOut, ColourOut, UnitOut, HsnOut, WarehouseOut,
    ProcessMasterCreate, ProcessMasterUpdate, ProcessMasterOut,
)
from app.schemas.production import StylePartCreate, StylePartOut

router = APIRouter(prefix="/master", tags=["master"])


def _conflict(exc: IntegrityError, on_duplicate: str, on_reference: str) -> HTTPException:
    detail = str(exc.orig) if exc.orig else str(exc)
    if "unique" in detail.lower() or "duplicate" in detail.lower():
        return HTTPException(409, on_duplicate)
    return HTTPException(409, on_reference)


async def _existing_by_name(db, model, company_id, name: str):
    """A record in this master with the same name, ignoring case and spaces at the ends."""
    result = await db.execute(
        select(model).where(
            model.company_id == company_id,
            func.lower(func.trim(model.name)) == name.lower(),
        ).limit(1)
    )
    return result.scalar_one_or_none()


# ── Brands ──────────────────────────────────────────────────────────────────

class BrandCreate(BaseModel):
    name: str = Field(max_length=100)


class BrandUpdate(BaseModel):
    name: str | None = Field(None, max_length=100)


@router.get("/brands")
async def list_brands(db: DBSession, user: AuthUser):
    user.require("master_data.view")
    result = await db.execute(
        select(Brand).where(Brand.company_id == user.company_id).order_by(Brand.name)
    )
    brands = result.scalars().all()
    return ApiResponse(success=True, data=[BrandOut.model_validate(b) for b in brands])


@router.post("/brands", status_code=201)
async def create_brand(body: BrandCreate, db: DBSession, user: AuthUser):
    user.require("master_data.create")
    name = body.name.strip()
    if not name:
        raise HTTPException(400, "Brand name is required")
    if await _existing_by_name(db, Brand, user.company_id, name):
        raise HTTPException(409, f"A brand called “{name}” already exists")
    brand = Brand(company_id=user.company_id, name=name)
    db.add(brand)
    try:
        await db.commit()
    except IntegrityError as exc:
        await db.rollback()
        raise _conflict(exc, "A brand with this name already exists", "Cannot create brand")
    await db.refresh(brand)
    return ApiResponse(success=True, data=BrandOut.model_validate(brand), message="Brand created")


@router.patch("/brands/{brand_id}")
async def update_brand(brand_id: UUID, body: BrandUpdate, db: DBSession, user: AuthUser):
    user.require("master_data.edit")
    result = await db.execute(
        select(Brand).where(Brand.id == brand_id, Brand.company_id == user.company_id)
    )
    brand = result.scalar_one_or_none()
    if not brand:
        raise HTTPException(404, "Brand not found")
    if body.name is not None:
        name = body.name.strip()
        if not name:
            raise HTTPException(400, "Brand name is required")
        brand.name = name
    try:
        await db.commit()
    except IntegrityError as exc:
        await db.rollback()
        raise _conflict(exc, "A brand with this name already exists", "Cannot update brand")
    await db.refresh(brand)
    return ApiResponse(success=True, data=BrandOut.model_validate(brand), message="Brand updated")


@router.delete("/brands/{brand_id}")
async def delete_brand(brand_id: UUID, db: DBSession, user: AuthUser):
    user.require("master_data.delete")
    result = await db.execute(
        select(Brand).where(Brand.id == brand_id, Brand.company_id == user.company_id)
    )
    brand = result.scalar_one_or_none()
    if not brand:
        raise HTTPException(404, "Brand not found")
    await db.delete(brand)
    try:
        await db.commit()
    except IntegrityError:
        await db.rollback()
        raise HTTPException(409, "Cannot delete — this brand is used by existing products, styles, or lots")
    return ApiResponse(success=True, message="Brand deleted")


# ── Style Parts ───────────────────────────────────────────────────────────────
# Production Module Reorganisation Phase 1 — reusable garment-part master
# (Front/Back/Collar/Sleeves, Waistband/Fly, ...), selectable from Style
# creation with inline "+ Add New Style Part", same pattern as Brands.

class StylePartUpdate(BaseModel):
    name: str | None = Field(None, max_length=100)
    is_active: bool | None = None


@router.get("/style-parts")
async def list_style_parts(db: DBSession, user: AuthUser, include_inactive: bool = False):
    user.require("master_data.view")
    stmt = select(StylePart).where(StylePart.company_id == user.company_id)
    if not include_inactive:
        stmt = stmt.where(StylePart.is_active.is_(True))
    result = await db.execute(stmt.order_by(StylePart.name))
    parts = result.scalars().all()
    return ApiResponse(success=True, data=[StylePartOut.model_validate(p) for p in parts])


@router.post("/style-parts", status_code=201)
async def create_style_part(body: StylePartCreate, db: DBSession, user: AuthUser):
    user.require("master_data.create")
    name = body.name.strip()
    if not name:
        raise HTTPException(400, "Style Part name is required")
    existing = await _existing_by_name(db, StylePart, user.company_id, name)
    if existing and existing.is_active:
        raise HTTPException(409, f"A style part called “{name}” already exists")
    if existing:
        # Hidden from pickers while inactive — bring it back rather than duplicate it.
        existing.is_active = True
        await db.commit()
        await db.refresh(existing)
        return ApiResponse(success=True, data=StylePartOut.model_validate(existing), message="Style Part restored")
    part = StylePart(company_id=user.company_id, name=name, created_at=datetime.now(timezone.utc))
    db.add(part)
    try:
        await db.commit()
    except IntegrityError as exc:
        await db.rollback()
        raise _conflict(exc, "A style part with this name already exists", "Cannot create style part")
    await db.refresh(part)
    return ApiResponse(success=True, data=StylePartOut.model_validate(part), message="Style Part created")


@router.patch("/style-parts/{part_id}")
async def update_style_part(part_id: UUID, body: StylePartUpdate, db: DBSession, user: AuthUser):
    user.require("master_data.edit")
    result = await db.execute(
        select(StylePart).where(StylePart.id == part_id, StylePart.company_id == user.company_id)
    )
    part = result.scalar_one_or_none()
    if not part:
        raise HTTPException(404, "Style Part not found")
    if body.name is not None:
        name = body.name.strip()
        if not name:
            raise HTTPException(400, "Style Part name is required")
        part.name = name
    if body.is_active is not None:
        part.is_active = body.is_active
    try:
        if body.name is not None:
            await db.flush()  # the new name must be visible to the SKU rebuild
            await refresh_skus_using(db, style_part_id=part.id)
        await db.commit()
    except IntegrityError as exc:
        await db.rollback()
        raise _conflict(exc, "A style part with this name already exists", "Cannot update style part")
    await db.refresh(part)
    return ApiResponse(success=True, data=StylePartOut.model_validate(part), message="Style Part updated")


# ── Categories ──────────────────────────────────────────────────────────────

_KIND = "^(yarn|fabric|trim|packing|raw_material|finished_good)$"


class CategoryCreate(BaseModel):
    name: str = Field(max_length=100)
    product_type: str | None = Field(None, pattern=_KIND)


class CategoryUpdate(BaseModel):
    name: str | None = Field(None, max_length=100)
    product_type: str | None = Field(None, pattern=_KIND)


@router.get("/categories")
async def list_categories(db: DBSession, user: AuthUser):
    user.require("master_data.view")
    result = await db.execute(
        select(Category).where(Category.company_id == user.company_id).order_by(Category.name)
    )
    cats = result.scalars().all()
    return ApiResponse(success=True, data=[CategoryOut.model_validate(c) for c in cats])


@router.post("/categories", status_code=201)
async def create_category(body: CategoryCreate, db: DBSession, user: AuthUser):
    user.require("master_data.create")
    name = body.name.strip()
    if not name:
        raise HTTPException(400, "Category name is required")
    if await _existing_by_name(db, Category, user.company_id, name):
        raise HTTPException(409, f"A category called “{name}” already exists")
    cat = Category(company_id=user.company_id, name=name, product_type=body.product_type)
    db.add(cat)
    try:
        await db.commit()
    except IntegrityError as exc:
        await db.rollback()
        raise _conflict(exc, "A category with this name already exists", "Cannot create category")
    await db.refresh(cat)
    return ApiResponse(success=True, data=CategoryOut.model_validate(cat), message="Category created")


@router.patch("/categories/{category_id}")
async def update_category(category_id: UUID, body: CategoryUpdate, db: DBSession, user: AuthUser):
    user.require("master_data.edit")
    result = await db.execute(
        select(Category).where(Category.id == category_id, Category.company_id == user.company_id)
    )
    cat = result.scalar_one_or_none()
    if not cat:
        raise HTTPException(404, "Category not found")
    if body.name is not None:
        name = body.name.strip()
        if not name:
            raise HTTPException(400, "Category name is required")
        cat.name = name
    if "product_type" in body.model_fields_set:
        cat.product_type = body.product_type
    try:
        await db.commit()
    except IntegrityError as exc:
        await db.rollback()
        raise _conflict(exc, "A category with this name already exists", "Cannot update category")
    await db.refresh(cat)
    return ApiResponse(success=True, data=CategoryOut.model_validate(cat), message="Category updated")


@router.delete("/categories/{category_id}")
async def delete_category(category_id: UUID, db: DBSession, user: AuthUser):
    user.require("master_data.delete")
    result = await db.execute(
        select(Category).where(Category.id == category_id, Category.company_id == user.company_id)
    )
    cat = result.scalar_one_or_none()
    if not cat:
        raise HTTPException(404, "Category not found")
    await db.delete(cat)
    try:
        await db.commit()
    except IntegrityError:
        await db.rollback()
        raise HTTPException(409, "Cannot delete — this category is used by existing products or sub-categories")
    return ApiResponse(success=True, message="Category deleted")


# ── Sizes ───────────────────────────────────────────────────────────────────

class SizeCreate(BaseModel):
    name: str = Field(max_length=20)
    sort_order: int = Field(0, ge=0, le=10000)


class SizeUpdate(BaseModel):
    name: str | None = Field(None, max_length=20)
    sort_order: int | None = Field(None, ge=0, le=10000)


@router.get("/sizes")
async def list_sizes(db: DBSession, user: AuthUser):
    user.require("master_data.view")
    result = await db.execute(
        select(Size).where(Size.company_id == user.company_id).order_by(Size.sort_order, Size.name)
    )
    sizes = result.scalars().all()
    return ApiResponse(success=True, data=[SizeOut.model_validate(s) for s in sizes])


@router.post("/sizes", status_code=201)
async def create_size(body: SizeCreate, db: DBSession, user: AuthUser):
    user.require("master_data.create")
    name = body.name.strip()
    if not name:
        raise HTTPException(400, "Size name is required")
    # Reuse an existing size typed in any case ("xl" → XL) instead of duplicating it.
    found = await _existing_by_name(db, Size, user.company_id, name)
    if found:
        return ApiResponse(success=True, data=SizeOut.model_validate(found))
    size = Size(company_id=user.company_id, name=name, sort_order=body.sort_order)
    db.add(size)
    await db.commit()
    await db.refresh(size)
    return ApiResponse(success=True, data=SizeOut.model_validate(size), message="Size created")


@router.patch("/sizes/{size_id}")
async def update_size(size_id: UUID, body: SizeUpdate, db: DBSession, user: AuthUser):
    user.require("master_data.edit")
    result = await db.execute(
        select(Size).where(Size.id == size_id, Size.company_id == user.company_id)
    )
    size = result.scalar_one_or_none()
    if not size:
        raise HTTPException(404, "Size not found")
    if body.name is not None:
        name = body.name.strip()
        if not name:
            raise HTTPException(400, "Size name is required")
        size.name = name
    if body.sort_order is not None:
        size.sort_order = body.sort_order
    try:
        if body.name is not None:
            await db.flush()  # the new name must be visible to the SKU rebuild
            await refresh_skus_using(db, size_id=size.id)
        await db.commit()
    except IntegrityError as exc:
        await db.rollback()
        raise _conflict(exc, "A size with this name already exists", "Cannot update size")
    await db.refresh(size)
    return ApiResponse(success=True, data=SizeOut.model_validate(size), message="Size updated")


@router.delete("/sizes/{size_id}")
async def delete_size(size_id: UUID, db: DBSession, user: AuthUser):
    user.require("master_data.delete")
    result = await db.execute(
        select(Size).where(Size.id == size_id, Size.company_id == user.company_id)
    )
    size = result.scalar_one_or_none()
    if not size:
        raise HTTPException(404, "Size not found")
    await db.delete(size)
    try:
        await db.commit()
    except IntegrityError:
        await db.rollback()
        raise HTTPException(409, "Cannot delete — this size is used by existing products, styles, or lots")
    return ApiResponse(success=True, message="Size deleted")


# ── Colours ─────────────────────────────────────────────────────────────────

_HEX = r"^(#[0-9A-Fa-f]{6})?$"   # #RRGGBB, or empty for none


class ColourCreate(BaseModel):
    name: str = Field(max_length=100)
    hex_code: str | None = Field(None, pattern=_HEX)


class ColourUpdate(BaseModel):
    name: str | None = Field(None, max_length=100)
    hex_code: str | None = Field(None, pattern=_HEX)


@router.get("/colours")
async def list_colours(db: DBSession, user: AuthUser):
    user.require("master_data.view")
    result = await db.execute(
        select(Colour).where(Colour.company_id == user.company_id).order_by(Colour.name)
    )
    colours = result.scalars().all()
    return ApiResponse(success=True, data=[ColourOut.model_validate(c) for c in colours])


@router.post("/colours", status_code=201)
async def create_colour(body: ColourCreate, db: DBSession, user: AuthUser):
    user.require("master_data.create")
    name = body.name.strip()
    if not name:
        raise HTTPException(400, "Colour name is required")
    if await _existing_by_name(db, Colour, user.company_id, name):
        raise HTTPException(409, f"A colour called “{name}” already exists")
    colour = Colour(company_id=user.company_id, name=name, hex_code=body.hex_code or None)
    db.add(colour)
    try:
        await db.commit()
    except IntegrityError as exc:
        await db.rollback()
        raise _conflict(exc, "A colour with this name already exists", "Cannot create colour")
    await db.refresh(colour)
    return ApiResponse(success=True, data=ColourOut.model_validate(colour), message="Colour created")


@router.patch("/colours/{colour_id}")
async def update_colour(colour_id: UUID, body: ColourUpdate, db: DBSession, user: AuthUser):
    user.require("master_data.edit")
    result = await db.execute(
        select(Colour).where(Colour.id == colour_id, Colour.company_id == user.company_id)
    )
    colour = result.scalar_one_or_none()
    if not colour:
        raise HTTPException(404, "Colour not found")
    if body.name is not None:
        name = body.name.strip()
        if not name:
            raise HTTPException(400, "Colour name is required")
        colour.name = name
    if body.hex_code is not None:
        colour.hex_code = body.hex_code or None
    try:
        if body.name is not None:
            await db.flush()  # the new name must be visible to the SKU rebuild
            await refresh_skus_using(db, colour_id=colour.id)
        await db.commit()
    except IntegrityError as exc:
        await db.rollback()
        raise _conflict(exc, "A colour with this name already exists", "Cannot update colour")
    await db.refresh(colour)
    return ApiResponse(success=True, data=ColourOut.model_validate(colour), message="Colour updated")


@router.delete("/colours/{colour_id}")
async def delete_colour(colour_id: UUID, db: DBSession, user: AuthUser):
    user.require("master_data.delete")
    result = await db.execute(
        select(Colour).where(Colour.id == colour_id, Colour.company_id == user.company_id)
    )
    colour = result.scalar_one_or_none()
    if not colour:
        raise HTTPException(404, "Colour not found")
    await db.delete(colour)
    try:
        await db.commit()
    except IntegrityError:
        await db.rollback()
        raise HTTPException(409, "Cannot delete — this colour is used by existing products, styles, or lots")
    return ApiResponse(success=True, message="Colour deleted")


# ── Process Master ──────────────────────────────────────────────────────────

@router.get("/processes")
async def list_processes(db: DBSession, user: AuthUser, used_for: str | None = None):
    """Process master; used_for=garment or fabric narrows to that list (plus
    processes used for both)."""
    user.require("master_data.view")
    q = select(ProcessMaster).where(ProcessMaster.company_id == user.company_id, ProcessMaster.is_active.is_(True))
    if used_for in ("garment", "fabric"):
        q = q.where(ProcessMaster.used_for.in_((used_for, "both")))
    result = await db.execute(q.order_by(ProcessMaster.sort_order, ProcessMaster.name))
    processes = result.scalars().all()
    return ApiResponse(success=True, data=[ProcessMasterOut.model_validate(p) for p in processes])


@router.post("/processes", status_code=201)
async def create_process(body: ProcessMasterCreate, db: DBSession, user: AuthUser):
    user.require("master_data.create")
    name = body.name.strip()
    if not name:
        raise HTTPException(400, "Process name is required")
    process = ProcessMaster(
        company_id=user.company_id, name=name, default_unit=body.default_unit,
        default_tolerance_pct=body.default_tolerance_pct, default_min_rate=body.default_min_rate,
        default_max_rate=body.default_max_rate, default_planned_rate=body.default_planned_rate,
        sort_order=body.sort_order, used_for=body.used_for, created_at=datetime.now(timezone.utc),
    )
    db.add(process)
    try:
        await db.commit()
    except IntegrityError as exc:
        await db.rollback()
        raise _conflict(exc, "A process with this name already exists", "Cannot create process")
    await db.refresh(process)
    return ApiResponse(success=True, data=ProcessMasterOut.model_validate(process), message="Process created")


@router.patch("/processes/{process_id}")
async def update_process(process_id: UUID, body: ProcessMasterUpdate, db: DBSession, user: AuthUser):
    user.require("master_data.edit")
    result = await db.execute(
        select(ProcessMaster).where(ProcessMaster.id == process_id, ProcessMaster.company_id == user.company_id)
    )
    process = result.scalar_one_or_none()
    if not process:
        raise HTTPException(404, "Process not found")
    if body.name is not None:
        name = body.name.strip()
        if not name:
            raise HTTPException(400, "Process name is required")
        process.name = name
    if body.used_for is not None:
        process.used_for = body.used_for
    if body.default_unit is not None:
        process.default_unit = body.default_unit
    if body.default_tolerance_pct is not None:
        process.default_tolerance_pct = body.default_tolerance_pct
    if body.default_min_rate is not None:
        process.default_min_rate = body.default_min_rate
    if body.default_max_rate is not None:
        process.default_max_rate = body.default_max_rate
    if body.default_planned_rate is not None:
        process.default_planned_rate = body.default_planned_rate
    if body.sort_order is not None:
        process.sort_order = body.sort_order
    if body.is_active is not None:
        process.is_active = body.is_active
    try:
        await db.commit()
    except IntegrityError as exc:
        await db.rollback()
        raise _conflict(exc, "A process with this name already exists", "Cannot update process")
    await db.refresh(process)
    return ApiResponse(success=True, data=ProcessMasterOut.model_validate(process), message="Process updated")


@router.delete("/processes/{process_id}")
async def delete_process(process_id: UUID, db: DBSession, user: AuthUser):
    user.require("master_data.delete")
    result = await db.execute(
        select(ProcessMaster).where(ProcessMaster.id == process_id, ProcessMaster.company_id == user.company_id)
    )
    process = result.scalar_one_or_none()
    if not process:
        raise HTTPException(404, "Process not found")
    await db.delete(process)
    try:
        await db.commit()
    except IntegrityError:
        await db.rollback()
        raise HTTPException(409, "Cannot delete — this process is used by existing styles or fabric runs")
    return ApiResponse(success=True, message="Process deleted")


# ── Units ───────────────────────────────────────────────────────────────────

_UNIT_TYPE = "^(weight|length|piece)$"


class UnitCreate(BaseModel):
    name: str = Field(max_length=50)
    abbreviation: str = Field(max_length=10)
    unit_type: str = Field("piece", pattern=_UNIT_TYPE)


class UnitUpdate(BaseModel):
    name: str | None = Field(None, max_length=50)
    abbreviation: str | None = Field(None, max_length=10)
    unit_type: str | None = Field(None, pattern=_UNIT_TYPE)


async def _unit_abbr_free(db, company_id, abbr: str, except_id=None) -> None:
    """One unit per abbreviation in a company, ignoring case."""
    q = select(Unit.id).where(Unit.company_id == company_id, func.lower(func.trim(Unit.abbreviation)) == abbr.lower())
    if except_id:
        q = q.where(Unit.id != except_id)
    if (await db.execute(q)).first():
        raise HTTPException(409, f"A unit with the abbreviation “{abbr}” already exists")


@router.get("/units")
async def list_units(db: DBSession, user: AuthUser):
    user.require("master_data.view")
    result = await db.execute(
        select(Unit).where(Unit.company_id == user.company_id).order_by(Unit.name)
    )
    units = result.scalars().all()
    return ApiResponse(success=True, data=[UnitOut.model_validate(u) for u in units])


@router.post("/units", status_code=201)
async def create_unit(body: UnitCreate, db: DBSession, user: AuthUser):
    user.require("master_data.create")
    name = body.name.strip()
    abbr = body.abbreviation.strip()
    if not name or not abbr:
        raise HTTPException(400, "Unit name and abbreviation are required")
    await _unit_abbr_free(db, user.company_id, abbr)
    unit = Unit(company_id=user.company_id, name=name, abbreviation=abbr, unit_type=body.unit_type)
    db.add(unit)
    try:
        await db.commit()
    except IntegrityError as exc:
        await db.rollback()
        raise _conflict(exc, "A unit with this abbreviation already exists", "Cannot create unit")
    await db.refresh(unit)
    return ApiResponse(success=True, data=UnitOut.model_validate(unit), message="Unit created")


@router.patch("/units/{unit_id}")
async def update_unit(unit_id: UUID, body: UnitUpdate, db: DBSession, user: AuthUser):
    user.require("master_data.edit")
    result = await db.execute(
        select(Unit).where(Unit.id == unit_id, Unit.company_id == user.company_id)
    )
    unit = result.scalar_one_or_none()
    if not unit:
        raise HTTPException(404, "Unit not found")
    if body.name is not None:
        name = body.name.strip()
        if not name:
            raise HTTPException(400, "Unit name is required")
        unit.name = name
    if body.abbreviation is not None:
        abbr = body.abbreviation.strip()
        if not abbr:
            raise HTTPException(400, "Unit abbreviation is required")
        await _unit_abbr_free(db, user.company_id, abbr, unit.id)
        unit.abbreviation = abbr
    if body.unit_type is not None:
        unit.unit_type = body.unit_type
    try:
        await db.commit()
    except IntegrityError as exc:
        await db.rollback()
        raise _conflict(exc, "A unit with this abbreviation already exists", "Cannot update unit")
    await db.refresh(unit)
    return ApiResponse(success=True, data=UnitOut.model_validate(unit), message="Unit updated")


@router.delete("/units/{unit_id}")
async def delete_unit(unit_id: UUID, db: DBSession, user: AuthUser):
    user.require("master_data.delete")
    result = await db.execute(
        select(Unit).where(Unit.id == unit_id, Unit.company_id == user.company_id)
    )
    unit = result.scalar_one_or_none()
    if not unit:
        raise HTTPException(404, "Unit not found")
    await db.delete(unit)
    try:
        await db.commit()
    except IntegrityError:
        await db.rollback()
        raise HTTPException(409, "Cannot delete — this unit is used by existing products or transactions")
    return ApiResponse(success=True, message="Unit deleted")


# ── Warehouses ──────────────────────────────────────────────────────────────
# No hard delete: warehouses are referenced throughout the inventory ledger,
# so "removing" one means deactivating it (is_active=False) via PATCH, matching
# the is_active filter already used by list_warehouses.

_WH_KIND = "^(|yarn|fabric|trim|packing|raw_material|finished_good)$"


class WarehouseCreate(BaseModel):
    name: str = Field(max_length=200)
    code: str | None = Field(None, max_length=20)
    address: str | None = Field(None, max_length=500)
    material_type: str | None = Field(None, pattern=_WH_KIND)


class WarehouseUpdate(BaseModel):
    name: str | None = Field(None, max_length=200)
    code: str | None = Field(None, max_length=20)
    address: str | None = Field(None, max_length=500)
    is_active: bool | None = None
    material_type: str | None = Field(None, pattern=_WH_KIND)


async def _wh_code_free(db, company_id, code: str | None, except_id=None) -> None:
    """One warehouse per code in a company, ignoring case."""
    if not code or not code.strip():
        return
    q = select(Warehouse.id).where(Warehouse.company_id == company_id,
                                   func.lower(func.trim(Warehouse.code)) == code.strip().lower())
    if except_id:
        q = q.where(Warehouse.id != except_id)
    if (await db.execute(q)).first():
        raise HTTPException(409, f"A warehouse with the code “{code.strip()}” already exists")


@router.get("/warehouses")
async def list_warehouses(db: DBSession, user: AuthUser, include_inactive: bool = False):
    user.require("master_data.view")
    stmt = select(Warehouse).where(Warehouse.company_id == user.company_id)
    if not include_inactive:
        stmt = stmt.where(Warehouse.is_active.is_(True))
    result = await db.execute(stmt.order_by(Warehouse.name))
    whs = result.scalars().all()
    return ApiResponse(success=True, data=[WarehouseOut.model_validate(w) for w in whs])


@router.post("/warehouses", status_code=201)
async def create_warehouse(body: WarehouseCreate, db: DBSession, user: AuthUser):
    user.require("master_data.create")
    name = body.name.strip()
    if not name:
        raise HTTPException(400, "Warehouse name is required")
    await _wh_code_free(db, user.company_id, body.code)
    wh = Warehouse(
        company_id=user.company_id, name=name, code=body.code or None, address=body.address or None,
        material_type=body.material_type or None,
    )
    db.add(wh)
    try:
        await db.commit()
    except IntegrityError as exc:
        await db.rollback()
        raise _conflict(exc, "A warehouse with this code already exists", "Cannot create warehouse")
    await db.refresh(wh)
    return ApiResponse(success=True, data=WarehouseOut.model_validate(wh), message="Warehouse created")


@router.patch("/warehouses/{warehouse_id}")
async def update_warehouse(warehouse_id: UUID, body: WarehouseUpdate, db: DBSession, user: AuthUser):
    user.require("master_data.edit")
    result = await db.execute(
        select(Warehouse).where(Warehouse.id == warehouse_id, Warehouse.company_id == user.company_id)
    )
    wh = result.scalar_one_or_none()
    if not wh:
        raise HTTPException(404, "Warehouse not found")
    if body.name is not None:
        name = body.name.strip()
        if not name:
            raise HTTPException(400, "Warehouse name is required")
        wh.name = name
    if body.code is not None:
        await _wh_code_free(db, user.company_id, body.code, wh.id)
        wh.code = body.code.strip() or None
    if body.address is not None:
        wh.address = body.address or None
    if body.is_active is not None:
        wh.is_active = body.is_active
    if "material_type" in body.model_fields_set:
        wh.material_type = body.material_type or None
    try:
        await db.commit()
    except IntegrityError as exc:
        await db.rollback()
        raise _conflict(exc, "A warehouse with this code already exists", "Cannot update warehouse")
    await db.refresh(wh)
    return ApiResponse(success=True, data=WarehouseOut.model_validate(wh), message="Warehouse updated")


# ── HSN Codes ───────────────────────────────────────────────────────────────
# HSN codes have no company_id — they're a shared national tax classification,
# not scoped per company.

_HSN = r"^\s*(\d{2}|\d{4}|\d{6}|\d{8})\s*$"   # HSN / SAC: 2, 4, 6 or 8 digits
GST_SLABS = {Decimal(x) for x in ("0", "0.1", "0.25", "1", "1.5", "3", "5", "6", "7.5", "12", "18", "28", "40")}


def _gst_slab(v: Decimal | None) -> Decimal | None:
    if v is not None and Decimal(v) not in GST_SLABS:
        raise ValueError("GST rate should be one of 0, 0.1, 0.25, 1, 1.5, 3, 5, 6, 7.5, 12, 18, 28 or 40%")
    return v


class HsnCreate(BaseModel):
    hsn: str = Field(pattern=_HSN)
    description: str | None = Field(None, max_length=500)
    gst_rate: Decimal = Decimal("5")
    cess_rate: Decimal = Field(Decimal("0"), ge=0, le=100)

    @field_validator("gst_rate")
    @classmethod
    def _slab(cls, v):
        return _gst_slab(v)


class HsnUpdate(BaseModel):
    hsn: str | None = Field(None, pattern=_HSN)
    description: str | None = Field(None, max_length=500)
    gst_rate: Decimal | None = None
    cess_rate: Decimal | None = Field(None, ge=0, le=100)

    @field_validator("gst_rate")
    @classmethod
    def _slab(cls, v):
        return _gst_slab(v)


# HSN codes are one list shared by every company. Any company may add a
# missing code; a company may change or delete only a code it added itself,
# and only while no other company's products use it. The rest are read-only.
SHARED_HSN_MESSAGE = "This HSN code is shared by every company, so it can't be changed here."


async def _hsn_used_by_others(db, ids, company_id) -> set:
    """Which of these HSN codes another company's products use. Goes through
    a database function so the answer is right with row-level security on."""
    if not ids:
        return set()
    rows = await db.execute(
        text("SELECT hsn_ids_used_by_other_companies(CAST(:c AS uuid), CAST(:ids AS uuid[]))"),
        {"c": str(company_id), "ids": [str(i) for i in ids]},
    )
    return {r[0] for r in rows}


async def _hsn_used_elsewhere(db, hsn_id, company_id) -> bool:
    return hsn_id in await _hsn_used_by_others(db, [hsn_id], company_id)


async def _editable_hsn(db, code: HsnCode, company_id) -> bool:
    return code.added_by_company_id == company_id and not await _hsn_used_elsewhere(db, code.id, company_id)


async def _hsn_out(db, code: HsnCode, company_id) -> HsnOut:
    out = HsnOut.model_validate(code)
    out.editable = await _editable_hsn(db, code, company_id)
    return out


async def _hsn_for_change(db, hsn_id: UUID, company_id) -> HsnCode:
    code = (await db.execute(select(HsnCode).where(HsnCode.id == hsn_id))).scalar_one_or_none()
    if not code:
        raise HTTPException(404, "HSN code not found")
    if code.added_by_company_id != company_id:
        raise HTTPException(403, SHARED_HSN_MESSAGE)
    if await _hsn_used_elsewhere(db, code.id, company_id):
        raise HTTPException(403, "Another company uses this HSN code, so it can't be changed here.")
    return code


@router.get("/hsn")
async def search_hsn(db: DBSession, user: AuthUser, q: str = ""):
    user.require("master_data.view")
    stmt = select(HsnCode).order_by(HsnCode.hsn)
    if q:
        pattern = like_contains(q)
        stmt = stmt.where(HsnCode.hsn.ilike(pattern, escape="\\") | HsnCode.description.ilike(pattern, escape="\\"))
    stmt = stmt.limit(50 if q else 5000)   # unfiltered: the whole list, for pickers that search in the browser
    codes = (await db.execute(stmt)).scalars().all()
    # Codes this company added and nobody else uses can be edited.
    mine = [c.id for c in codes if c.added_by_company_id == user.company_id]
    used_elsewhere = await _hsn_used_by_others(db, mine, user.company_id)
    data = []
    for c in codes:
        out = HsnOut.model_validate(c)
        out.editable = c.added_by_company_id == user.company_id and c.id not in used_elsewhere
        data.append(out)
    return ApiResponse(success=True, data=data)


@router.post("/hsn", status_code=201)
async def create_hsn(body: HsnCreate, db: DBSession, user: AuthUser):
    user.require("master_data.create")
    hsn = body.hsn.strip()
    if not hsn:
        raise HTTPException(400, "HSN code is required")
    code = HsnCode(hsn=hsn, description=body.description or None, gst_rate=body.gst_rate, cess_rate=body.cess_rate,
                   added_by_company_id=user.company_id)
    db.add(code)
    try:
        await db.commit()
    except IntegrityError as exc:
        await db.rollback()
        raise _conflict(exc, "This HSN code already exists", "Cannot create HSN code")
    await db.refresh(code)
    return ApiResponse(success=True, data=await _hsn_out(db, code, user.company_id), message="HSN code created")


@router.patch("/hsn/{hsn_id}")
async def update_hsn(hsn_id: UUID, body: HsnUpdate, db: DBSession, user: AuthUser):
    user.require("master_data.edit")
    code = await _hsn_for_change(db, hsn_id, user.company_id)
    if body.hsn is not None:
        hsn = body.hsn.strip()
        if not hsn:
            raise HTTPException(400, "HSN code is required")
        code.hsn = hsn
    if body.description is not None:
        code.description = body.description or None
    if body.gst_rate is not None:
        code.gst_rate = body.gst_rate
    if body.cess_rate is not None:
        code.cess_rate = body.cess_rate
    try:
        await db.commit()
    except IntegrityError as exc:
        await db.rollback()
        raise _conflict(exc, "This HSN code already exists", "Cannot update HSN code")
    await db.refresh(code)
    return ApiResponse(success=True, data=await _hsn_out(db, code, user.company_id), message="HSN code updated")


@router.delete("/hsn/{hsn_id}")
async def delete_hsn(hsn_id: UUID, db: DBSession, user: AuthUser):
    user.require("master_data.delete")
    code = await _hsn_for_change(db, hsn_id, user.company_id)
    await db.delete(code)
    try:
        await db.commit()
    except IntegrityError:
        await db.rollback()
        raise HTTPException(409, "Cannot delete — this HSN code is used by existing products")
    return ApiResponse(success=True, message="HSN code deleted")
