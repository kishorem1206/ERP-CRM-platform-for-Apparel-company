"""Attachments kept in the database (STORAGE_BACKEND=db, the default): they
upload, list with a URL the app can fetch, download byte-for-byte and delete,
so nothing depends on a disk that a redeploy wipes.

Run: python -m pytest tests/test_attachments_db.py -q
"""
import asyncio
import io
from types import SimpleNamespace
from uuid import uuid4

from sqlalchemy import select
from starlette.datastructures import Headers, UploadFile

from app.api.v1.endpoints import attachments as ep
from app.core.config import settings
from app.db.session import AsyncSessionLocal
from app.models.master import FileAttachment
from app.models.user import User

PDF = b"%PDF-1.4\n1 0 obj<<>>endobj\ntrailer<<>>\n%%EOF\n" + bytes(range(256)) * 10


async def _scenario():
    old = settings.STORAGE_BACKEND
    settings.STORAGE_BACKEND = "db"
    async with AsyncSessionLocal() as db:
        user_id, company_id = (await db.execute(select(User.id, User.company_id).order_by(User.created_at).limit(1))).one()
        user = SimpleNamespace(user_id=user_id, company_id=company_id, require=lambda *_: None)
        entity = str(uuid4())
        att_id = None
        try:
            up = UploadFile(io.BytesIO(PDF), filename="challan 12.pdf", headers=Headers({"content-type": "application/pdf"}))
            res = await ep.upload(user=user, db=db, file=up, entity_type="fabric_production", entity_id=entity)
            att_id = res.data["attachment_id"]
            assert res.data["file_url"] == f"/api/v1/attachments/{att_id}/file"
            stored = (await db.execute(select(FileAttachment.file_url).where(FileAttachment.id == att_id))).scalar_one()
            assert stored == f"db://{att_id}"

            listed = (await ep.list_attachments(entity_type="fabric_production", entity_id=entity, user=user, db=db)).data
            assert [a["url"] for a in listed] == [f"/api/v1/attachments/{att_id}/file"]

            got = await ep.download_attachment(attachment_id=att_id, user=user, db=db)
            assert got.body == PDF and got.media_type == "application/pdf"
            assert "challan%2012.pdf" in got.headers["content-disposition"]

            other = SimpleNamespace(user_id=user_id, company_id=uuid4(), require=lambda *_: None)
            try:
                await ep.download_attachment(attachment_id=att_id, user=other, db=db)
                raise AssertionError("another company must not read this file")
            except ep.HTTPException as e:
                assert e.status_code == 404

            await ep.delete_attachment(attachment_id=att_id, user=user, db=db)
            att_id = None
            assert (await ep.list_attachments(entity_type="fabric_production", entity_id=entity, user=user, db=db)).data == []
        finally:
            settings.STORAGE_BACKEND = old
            if att_id:
                await db.execute(FileAttachment.__table__.delete().where(FileAttachment.id == att_id))
                await db.commit()


def test_attachments_kept_in_database():
    asyncio.run(_scenario())
