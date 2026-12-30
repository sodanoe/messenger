"""News-channel posting policy on synthetic data, no network/real DB."""
import asyncio
from types import SimpleNamespace
from unittest.mock import AsyncMock

import pytest
from fastapi import HTTPException
from pydantic import ValidationError

from app.models.chat import ChatType
from app.schemas.channel import CreateChannelRequest, UpdateChannelRequest
from app.services.chat_policy import require_channel_post


def test_open_default_and_policy_schema():
    assert CreateChannelRequest(name="Test", slug="test").posting_policy == "open"
    assert UpdateChannelRequest(posting_policy="news", author_ids=[7, 8]).author_ids == [7, 8]
    assert UpdateChannelRequest(author_ids=[]).author_ids == []
    for invalid in (
        {}, {"posting_policy": "private"}, {"author_ids": [1, 1]}, {"author_ids": [True]},
        {"author_ids": ["7"]}, {"author_ids": [0]}, {"author_ids": [2**31]},
        {"author_ids": list(range(1, 1002))}, {"visibility": "private"},
    ):
        with pytest.raises(ValidationError):
            UpdateChannelRequest.model_validate(invalid)


@pytest.mark.parametrize("visibility", ["public", "private"])
def test_news_policy_decoupled_visibility(visibility):
    asyncio.run(_exercise_news_policy(visibility))


async def _exercise_news_policy(visibility):
    chat = SimpleNamespace(type=ChatType.group, id=1)
    db = SimpleNamespace(get=AsyncMock(return_value=SimpleNamespace(
        posting_policy="news", owner_id=1, visibility=visibility
    )))
    members = [SimpleNamespace(user_id=uid, channel_author=uid == 2) for uid in (1, 2, 3)]
    await require_channel_post(db, chat, 1, None, members)
    await require_channel_post(db, chat, 2, None, members)
    with pytest.raises(HTTPException) as error:
        await require_channel_post(db, chat, 3, None, members)
    assert error.value.status_code == 403
    await require_channel_post(db, chat, 3, 10, members)
    # Revocation and rejoin create no inherited rights.
    members[1].channel_author = False
    with pytest.raises(HTTPException):
        await require_channel_post(db, chat, 2, None, members)


def test_open_group_direct_and_thread_preserved():
    asyncio.run(_exercise_open_group())


async def _exercise_open_group():
    db = SimpleNamespace(get=AsyncMock(return_value=None))
    chat = SimpleNamespace(type=ChatType.group, id=1)
    await require_channel_post(db, chat, 1, None, [])
    db.get.return_value = SimpleNamespace(posting_policy="open", owner_id=5)
    await require_channel_post(db, chat, 1, None, [])
    db.get.reset_mock()
    await require_channel_post(db, chat, 1, 2, [])
    await require_channel_post(db, SimpleNamespace(type=ChatType.direct), 1, None, [])
    db.get.assert_not_awaited()


def test_owner_updates_grants_atomically():
    asyncio.run(_exercise_owner_updates())


async def _exercise_owner_updates():
    from app.models.chat import ChatRole
    from app.services.channel_service import ChannelService

    service = object.__new__(ChannelService)
    owner = SimpleNamespace(user_id=1, role=ChatRole.admin, channel_author=False)
    peer = SimpleNamespace(user_id=2, role=ChatRole.member, channel_author=False)
    channel = SimpleNamespace(owner_id=1, visibility="private", posting_policy="open",
                              slug="news-test", description="")
    chat = SimpleNamespace(id=10, archived=False, name="News", created_at=None)
    service._locked = AsyncMock(return_value=(channel, chat))
    service.members = SimpleNamespace(
        get_single_member=AsyncMock(return_value=owner),
        get_members=AsyncMock(return_value=[owner, peer]),
        get_member_ids=AsyncMock(return_value=[1, 2]),
    )
    service.users = SimpleNamespace(active_ids=AsyncMock(return_value={1, 2}))
    service.db = SimpleNamespace(commit=AsyncMock())
    service.notifier = SimpleNamespace(chat_updated=AsyncMock())
    result = await service.update(10, 1, UpdateChannelRequest(posting_policy="news", author_ids=[2]))
    assert result["posting_policy"] == "news" and peer.channel_author
    service.db.commit.assert_awaited_once()
    service.notifier.chat_updated.assert_awaited_once_with([1, 2], 10)
    service.db.commit.reset_mock()
    for illegal_ids in ([1], [3]):
        with pytest.raises(HTTPException):
            await service.update(10, 1, UpdateChannelRequest(author_ids=illegal_ids))
    assert peer.channel_author
    service.db.commit.assert_not_awaited()
    service.members.get_single_member.return_value = peer
    with pytest.raises(HTTPException) as error:
        await service.update(10, 2, UpdateChannelRequest(author_ids=[]))
    assert error.value.status_code == 403
    assert peer.channel_author
    service.members.get_single_member.return_value = owner
    service.users.active_ids.return_value = {1}
    await service.update(10, 1, UpdateChannelRequest(author_ids=[]))
    assert not peer.channel_author
