"""History reads use membership in the data query and recheck before release."""
import asyncio
from types import SimpleNamespace
from unittest.mock import AsyncMock, MagicMock

import pytest
from fastapi import HTTPException
from sqlalchemy.dialects import postgresql

from app.repositories.chat.message_repo import MessageRepo
from app.repositories.media_repo import MediaRepository
from app.services.message_service import MessageService


def test_private_history_and_gallery_sql_include_viewer():
    async def run():
        db = AsyncMock()
        db.execute.return_value = MagicMock()
        await MessageRepo(db).get_history_with_details(4, None, 2, viewer_id=3)
        history = db.execute.call_args.args[0]
        await MessageRepo(db).list_threads(4, 3, None, 2)
        threads = db.execute.call_args.args[0]
        await MediaRepository(db).gallery(4, 3, None, 2)
        gallery = db.execute.call_args.args[0]
        for query in (history, threads, gallery):
            sql = str(query.compile(dialect=postgresql.dialect(), compile_kwargs={"literal_binds": True}))
            assert "JOIN chat_members" in sql and "chat_members.user_id = 3" in sql
    asyncio.run(run())


def test_history_rechecks_membership_after_render():
    async def run():
        service = MessageService(AsyncMock())
        service.members.get_single_member = AsyncMock(side_effect=[object(), None])
        service.delivery.latest = AsyncMock(return_value=4)
        service.messages.get_history_with_details = AsyncMock(return_value=[(SimpleNamespace(id=1),)])
        service.renderer.render = AsyncMock(return_value=[{"id": 1, "content": "synthetic"}])
        with pytest.raises(HTTPException) as exc:
            await service.get_history(2, 3, None, mark_read=False)
        assert exc.value.status_code == 403
        assert service.messages.get_history_with_details.call_args.kwargs["viewer_id"] == 3
        assert service.renderer.render.await_count == 1
        assert service.members.get_single_member.await_count == 2
    asyncio.run(run())
