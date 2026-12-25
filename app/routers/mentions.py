import asyncio

from fastapi import APIRouter, Depends, Query
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.deps import get_current_user, get_db
from app.crypto.service import async_decrypt_safe
from app.models.chat import ChatType
from app.models.user import User
from app.schemas.ids import CursorId
from app.repositories.chat.mention_repo import MentionRepo
from app.schemas.mention import MentionListResponse
from app.services import group_reads

router = APIRouter(prefix="/mentions", tags=["mentions"])


@router.get("/", response_model=MentionListResponse)
async def list_mentions(
    cursor: CursorId = None,
    limit: int = Query(50, ge=1, le=100),
    user: User = Depends(get_current_user),
    db: AsyncSession = Depends(get_db),
):
    rows = await MentionRepo(db).inbox(user.id, cursor, limit + 1)
    page = rows[:limit]
    contents = await asyncio.gather(*(async_decrypt_safe(row[0].content_encrypted) for row in page))
    legacy_groups = list({msg.chat_id for msg, _, kind, _, read, _ in page if kind == ChatType.group and read is None})
    legacy_read = await group_reads.positions(legacy_groups, user.id)
    return {
        "mentions": [{
            "message_id": msg.id, "chat_id": msg.chat_id, "chat_name": chat_name,
            "sender_id": msg.sender_id, "sender_username": username,
            "content_preview": content[:240], "created_at": msg.created_at,
            "thread_root_id": msg.thread_root_id,
            "read": max(read if read is not None else legacy_read.get(msg.chat_id, 0), thread_read or 0) >= msg.id,
        } for (msg, chat_name, _, username, read, thread_read), content in zip(page, contents)],
        "next_cursor": page[-1][0].id if len(rows) > limit else None,
    }
