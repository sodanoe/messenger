"""Album input, ordered relation queries and ACL regression using synthetic data."""
import asyncio
from types import SimpleNamespace
from unittest.mock import AsyncMock

import pytest
from fastapi import HTTPException
from pydantic import ValidationError
from sqlalchemy import create_engine, select
from sqlalchemy.orm import Session

from app.models.media_file import MediaFile
from app.repositories.media_access_repo import MediaAccessRepository
from app.repositories.media_repo import MediaRepository
from app.repositories.message_attachment_repo import MessageAttachmentRepo
from app.schemas.chat import SendMessageRequest
from app.services.message_service import MessageService


@pytest.mark.parametrize("body", [
    {"media_ids": []}, {"media_ids": [1, 1]}, {"media_ids": list(range(1, 12))},
    {"media_ids": [True]}, {"media_ids": ["1"]}, {"media_ids": [0]},
    {"media_ids": [2], "media_id": 1}, {"media_ids": [2**31]},
])
def test_invalid_album_request(body):
    with pytest.raises(ValidationError):
        SendMessageRequest.model_validate(body)


def test_order_and_legacy_request():
    assert SendMessageRequest(media_ids=[4, 1, 9]).media_ids == [4, 1, 9]
    assert SendMessageRequest(media_id=4).media_id == 4
    assert MessageService._normalize_media_ids(None, [4, 1, 9]) == [4, 1, 9]
    assert MessageService._normalize_media_ids(4, None) == [4]
    with pytest.raises(HTTPException):
        MessageService._normalize_media_ids(4, [1])


class AsyncSQLite:
    def __init__(self, session):
        self.session = session

    async def execute(self, query):
        return self.session.execute(query)

    async def scalars(self, query):
        return self.session.scalars(query)


def test_album_acl_retention_and_gallery_sql():
    """Run the actual ORM-generated SQL over isolated, entirely synthetic rows."""
    engine = create_engine("sqlite:///:memory:")
    with engine.begin() as conn:
        for ddl in (
            "CREATE TABLE media_files(id INTEGER PRIMARY KEY, uploader_id INTEGER, blob_id INTEGER, message_id INTEGER, path TEXT, original_name TEXT, size INTEGER, created_at TEXT)",
            "CREATE TABLE media_blobs(id INTEGER PRIMARY KEY, path TEXT)",
            "CREATE TABLE chat_messages(id INTEGER PRIMARY KEY, chat_id INTEGER, media_id INTEGER, is_deleted BOOLEAN)",
            "CREATE TABLE chat_members(chat_id INTEGER, user_id INTEGER)",
            "CREATE TABLE message_attachments(message_id INTEGER, position INTEGER, media_id INTEGER)",
            "INSERT INTO media_files VALUES(1,1,NULL,NULL,'/media/first.jpg','first',1,'2026-01-01'),(2,1,NULL,NULL,'/media/extra.jpg','extra',2,'2026-01-01'),(3,1,NULL,NULL,'/media/third.jpg','third',3,'2026-01-01'),(4,1,NULL,NULL,'/media/other.jpg','other',4,'2026-01-01'),(5,1,NULL,NULL,'/media/orphan.jpg','orphan',5,'2026-01-01'),(6,1,NULL,NULL,'/media/deleted.jpg','deleted',6,'2026-01-01')",
            "INSERT INTO chat_messages VALUES(10,11,1,0),(9,11,4,0),(8,12,NULL,1)",
            "INSERT INTO chat_members VALUES(11,1),(11,2),(12,1)",
            "INSERT INTO message_attachments VALUES(10,1,3),(10,2,2),(8,1,6)",
        ):
            conn.exec_driver_sql(ddl)
    with Session(engine) as session:
        db = AsyncSQLite(session)

        async def verify():
            access = MediaAccessRepository(db)
            assert await access.lookup("extra.jpg", 2, False)
            assert not await access.lookup("extra.jpg", 3, False)
            assert not await access.lookup("orphan.jpg", 2, False)
            assert await access.lookup("orphan.jpg", 1, False)
            assert not await access.lookup("deleted.jpg", 1, False)
            media = MediaRepository(db)
            refs = session.scalars(select(MediaFile.id).where(media._live_reference())).all()
            assert sorted(refs) == [1, 2, 3, 4]
            assert await media.lock_chat_files(11) == [1, 2, 3, 4]
            assert await media.lock_chat_files(12) == [6]
            assert await media.lock_chat_files(999) == []
            gallery = await media.gallery(11, 2, None, 1)
            assert [(r.id, r.attachment_id) for r in gallery] == [(10, 1), (10, 3), (10, 2)]
            more = await media.gallery(11, 2, 10, 1)
            assert [(r.id, r.attachment_id) for r in more] == [(9, 4)]
            assert not await media.gallery(11, 3, None, 10)
            attached = await MessageAttachmentRepo(db).additional([10])
            assert [file.id for file in attached[10]] == [3, 2]

        asyncio.run(verify())
    engine.dispose()


def test_inline_references_must_be_owned_attached_images():
    rich = SimpleNamespace(blocks=[SimpleNamespace(type="image", attachment_id=3)])
    files = {3: SimpleNamespace(path="/media/image.jpg")}
    MessageService._require_rich_attachments(rich, files)
    with pytest.raises(HTTPException):
        MessageService._require_rich_attachments(rich, {})
    with pytest.raises(HTTPException):
        MessageService._require_rich_attachments(rich, {3: SimpleNamespace(path="/media/file.bin")})


def test_album_ownership_and_type_checked_before_write():
    async def verify():
        db = AsyncMock()
        svc = MessageService(db)
        db.scalars.return_value = [SimpleNamespace(id=1, path="/media/first.jpg")]
        with pytest.raises(HTTPException) as exc:
            await svc._owned_media(7, [1, 2], images_only=True)
        assert exc.value.status_code == 404
        db.scalars.return_value = [SimpleNamespace(id=1, path="/media/first.jpg"), SimpleNamespace(id=2, path="/media/file.bin")]
        with pytest.raises(HTTPException) as exc:
            await svc._owned_media(7, [1, 2], images_only=True)
        assert exc.value.status_code == 422
        assert [*await svc._owned_media(7, [1, 2], images_only=False)] == [1, 2]

    asyncio.run(verify())
