"""Shared conversation write policy; callers must hold the chat row lock."""
from fastapi import HTTPException

from sqlalchemy.ext.asyncio import AsyncSession

from app.models.channel import Channel
from app.models.chat import Chat, ChatMember, ChatType


def require_active_chat(chat: Chat) -> None:
    if chat.archived:
        raise HTTPException(409, "Chat is archived")

async def require_channel_post(db: AsyncSession, chat: Chat, sender_id: int,
                               thread_root_id: int | None, members: list[ChatMember]) -> None:
    """Under the chat row lock, after membership and account authorization.

    A plain reply_to_id is still a top-level post. Thread anchors are validated
    by the canonical send path before writing any message.
    """
    if chat.type != ChatType.group or thread_root_id is not None:
        return
    channel = await db.get(Channel, chat.id)
    if channel is None or channel.posting_policy == "open":
        return
    if channel.owner_id == sender_id or any(
        member.user_id == sender_id and member.channel_author for member in members
    ):
        return
    raise HTTPException(403, "Only channel authors can create posts")
