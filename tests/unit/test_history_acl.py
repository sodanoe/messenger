"""History reads use membership in the data query and recheck before release."""
import asyncio
from types import SimpleNamespace
from collections import namedtuple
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
        sql = str(history.compile(dialect=postgresql.dialect(), compile_kwargs={"literal_binds": True}))
        # Same-statement uncorrelated membership gate must check the exact
        # viewer and the very same chat as the history predicate.
        assert "EXISTS (SELECT 1" in sql and "JOIN chat_members" not in sql
        membership = sql.split("EXISTS (SELECT 1", 1)[1].split(")", 1)[0]
        assert "FROM chat_members" in membership and "chat_messages" not in membership
        assert "chat_members.chat_id = 4" in membership and "chat_members.user_id = 3" in membership
        assert "chat_messages.chat_id = 4" in sql
        for query in (threads, gallery):
            sql = str(query.compile(dialect=postgresql.dialect(), compile_kwargs={"literal_binds": True}))
            assert "JOIN chat_members" in sql and "chat_members.user_id = 3" in sql
    asyncio.run(run())


def test_history_rechecks_membership_after_render():
    async def run():
        service = MessageService(AsyncMock())
        service.members.get_single_member = AsyncMock(side_effect=[object(), None])
        service.delivery.latest = AsyncMock(return_value=4)
        service.messages.get_history_with_details = AsyncMock(return_value=[namedtuple("HistoryRow", "message candidate_total")(SimpleNamespace(id=1), 1)])
        service.renderer.render = AsyncMock(return_value=[{"id": 1, "content": "synthetic"}])
        with pytest.raises(HTTPException) as exc:
            await service.get_history(2, 3, None, mark_read=False)
        assert exc.value.status_code == 403
        assert service.messages.get_history_with_details.call_args.kwargs["viewer_id"] == 3
        assert service.renderer.render.await_count == 1
        assert service.members.get_single_member.await_count == 2
    asyncio.run(run())


@pytest.mark.parametrize('route', ['history', 'directory'])
def test_thread_reads_reuse_counts_and_recheck_membership(route):
    async def run():
        db = AsyncMock()
        db.get.side_effect = [SimpleNamespace(chat_id=2), None]
        db.scalars.return_value = []
        service = MessageService(db)
        service.members.get_single_member = AsyncMock(side_effect=[object(), None])
        root = (SimpleNamespace(id=5, chat_id=2, thread_root_id=None, content_format="markdown-v1"),)
        service.messages.get_history_with_details = AsyncMock(side_effect=[[root], []])
        service.messages.list_threads = AsyncMock(return_value=[(5, 17, 22)])
        service.messages.rich_ids = AsyncMock(return_value=set())
        service.messages.thread_counts = AsyncMock(return_value={5: 17})
        renderer = service.renderer
        renderer.reactions.with_sticker_paths = AsyncMock(return_value=[])
        renderer.mentions.for_messages = AsyncMock(return_value={})
        renderer._decrypt_history_rows = AsyncMock(return_value=(['root'], ['']))
        renderer._assemble_messages = MagicMock(return_value=[{'id': 5}])
        renderer.messages.thread_counts = AsyncMock(side_effect=AssertionError('unexpected recount'))
        with pytest.raises(HTTPException) as exc:
            if route == 'history':
                await service.get_thread(2, 3, 5, None, 50)
            else:
                await service.list_threads(2, 3, None, 50)
        assert exc.value.status_code == 403
        assert service.members.get_single_member.await_count == 2
        assert service.messages.thread_counts.await_count == (1 if route == 'history' else 0)
        assert renderer._assemble_messages.return_value[0]['thread_reply_count'] == 17
    asyncio.run(run())
