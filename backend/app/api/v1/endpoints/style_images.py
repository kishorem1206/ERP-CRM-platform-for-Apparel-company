"""Style pictures: product photos and size-chart images.

Any image a phone or computer produces is accepted (JPEG, PNG, WebP, GIF,
HEIC/HEIF from iPhones, AVIF, TIFF, BMP, SVG...). Raster images are shrunk to
at most 2000px on the long side and saved as JPEG (or PNG when they have
transparency), so every picture shows in every browser and stays small.
SVG is kept as drawn.
"""
import io
from datetime import datetime, timezone
from uuid import UUID

from fastapi import APIRouter, File, Form, HTTPException, Response, UploadFile
from pydantic import BaseModel
from sqlalchemy import func, select

from app.api.v1.deps import AuthUser, DBSession
from app.models.production import Style, StyleImage
from app.schemas.base import ApiResponse
from app.services.storage_quota import ensure_room

router = APIRouter(prefix="/production/styles", tags=["production"])

KINDS = {"product", "size_chart"}
MAX_UPLOAD = 25 * 1024 * 1024
MAX_SIDE = 2000
MAX_PER_KIND = 20


def _prepare(data: bytes, file_name: str, content_type: str) -> tuple[bytes, str, int | None, int | None]:
    """Returns (bytes to store, mime type, width, height)."""
    head = data[:512].lstrip().lower()
    if content_type == "image/svg+xml" or file_name.lower().endswith(".svg") or head.startswith(b"<svg") or (head.startswith(b"<?xml") and b"<svg" in data[:2048].lower()):
        if b"<script" in data.lower():
            raise HTTPException(415, "This SVG contains scripts, so it can't be used as a picture")
        return data, "image/svg+xml", None, None

    from PIL import Image, ImageOps, UnidentifiedImageError
    try:
        import pillow_heif
        pillow_heif.register_heif_opener()
    except ImportError:  # pragma: no cover - optional on dev machines
        pass

    try:
        img = Image.open(io.BytesIO(data))
        img.seek(0)
        if img.format == "JPEG":
            # Decode big camera JPEGs at a reduced scale: far less memory on a small server.
            img.draft("RGB", (MAX_SIDE, MAX_SIDE))
        img = ImageOps.exif_transpose(img)   # phone photos: honour the rotation flag
    except (UnidentifiedImageError, OSError, ValueError, Image.DecompressionBombError):
        raise HTTPException(415, f"“{file_name}” isn't a picture this app can read")

    img.thumbnail((MAX_SIDE, MAX_SIDE))
    has_alpha = img.mode in ("RGBA", "LA", "PA") or (img.mode == "P" and "transparency" in img.info)
    out = io.BytesIO()
    if has_alpha:
        img.convert("RGBA").save(out, "PNG", optimize=True)
        mime = "image/png"
    else:
        img.convert("RGB").save(out, "JPEG", quality=85, optimize=True, progressive=True)
        mime = "image/jpeg"
    return out.getvalue(), mime, img.width, img.height


class StyleImageOut(BaseModel):
    id: UUID
    kind: str
    file_name: str
    mime_type: str
    file_size: int
    width: int | None = None
    height: int | None = None
    sort_order: int
    created_at: datetime
    model_config = {"from_attributes": True}


async def _style(db, style_id: UUID, company_id: UUID) -> Style:
    style = (await db.execute(select(Style).where(Style.id == style_id, Style.company_id == company_id))).scalar_one_or_none()
    if not style:
        raise HTTPException(404, "Style not found")
    return style


@router.get("/{style_id}/images")
async def list_images(style_id: UUID, db: DBSession, user: AuthUser):
    user.require("production.view")
    await _style(db, style_id, user.company_id)
    rows = (await db.execute(
        select(StyleImage).where(StyleImage.style_id == style_id)
        .order_by(StyleImage.kind, StyleImage.sort_order, StyleImage.created_at)
    )).scalars().all()
    return ApiResponse(success=True, data=[StyleImageOut.model_validate(r) for r in rows])


@router.post("/{style_id}/images", status_code=201)
async def upload_image(
    style_id: UUID, db: DBSession, user: AuthUser,
    file: UploadFile = File(...), kind: str = Form("product"),
):
    user.require("production.edit")
    if kind not in KINDS:
        raise HTTPException(400, "kind must be product or size_chart")
    await _style(db, style_id, user.company_id)
    count = (await db.execute(
        select(func.count()).select_from(StyleImage).where(StyleImage.style_id == style_id, StyleImage.kind == kind)
    )).scalar() or 0
    if count >= MAX_PER_KIND:
        raise HTTPException(400, f"A style can keep up to {MAX_PER_KIND} pictures of each kind")

    data = await file.read()
    if not data:
        raise HTTPException(400, "The file is empty")
    if len(data) > MAX_UPLOAD:
        raise HTTPException(413, "Pictures can be up to 25 MB")
    name = (file.filename or "picture").strip()[:300]
    stored, mime, width, height = _prepare(data, name, (file.content_type or "").lower())
    await ensure_room(db, user.company_id, len(stored))

    img = StyleImage(
        company_id=user.company_id, style_id=style_id, kind=kind, file_name=name, mime_type=mime,
        file_size=len(stored), width=width, height=height, data=stored, sort_order=count,
        created_at=datetime.now(timezone.utc), created_by=user.user_id,
    )
    db.add(img)
    await db.flush()
    return ApiResponse(success=True, data=StyleImageOut.model_validate(img), message="Picture added")


@router.get("/{style_id}/images/{image_id}/file")
async def image_file(style_id: UUID, image_id: UUID, db: DBSession, user: AuthUser):
    user.require("production.view")
    row = (await db.execute(
        select(StyleImage.data, StyleImage.mime_type, StyleImage.file_name)
        .where(StyleImage.id == image_id, StyleImage.style_id == style_id, StyleImage.company_id == user.company_id)
    )).first()
    if not row:
        raise HTTPException(404, "Picture not found")
    headers = {"Cache-Control": "private, max-age=86400"}
    if row.mime_type == "image/svg+xml":
        headers["Content-Security-Policy"] = "default-src 'none'; style-src 'unsafe-inline'"
    return Response(content=row.data, media_type=row.mime_type, headers=headers)


@router.delete("/{style_id}/images/{image_id}", status_code=204)
async def delete_image(style_id: UUID, image_id: UUID, db: DBSession, user: AuthUser):
    user.require("production.edit")
    img = (await db.execute(
        select(StyleImage).where(StyleImage.id == image_id, StyleImage.style_id == style_id,
                                 StyleImage.company_id == user.company_id)
    )).scalar_one_or_none()
    if not img:
        raise HTTPException(404, "Picture not found")
    await db.delete(img)
