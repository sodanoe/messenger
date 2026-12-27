"""Explicit machine API; membership checks and delivery reuse existing services."""
from fastapi import APIRouter, Depends, Query, HTTPException
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.bot_auth import BotPrincipal, get_bot
from app.core.database import get_db
from app.core.deps import limit_message_writes
from app.models.chat import Chat, ChatMember, ChatType
from app.models.user import User
from app.schemas.bots import BotChatsResponse, BotSendMessageRequest, BotSentMessageResponse
from app.schemas.chat import MessageHistoryResponse
from app.schemas.ids import CursorId, PathId
from app.services.message_service import MessageService

router = APIRouter(prefix="/bot", tags=["bot"])


@router.get("/chats", response_model=BotChatsResponse)
async def list_chats(cursor: CursorId = None, limit: int = Query(50, ge=1, le=100),
                     bot: BotPrincipal = Depends(get_bot), db: AsyncSession = Depends(get_db)):
    bot.require("chats:read")
    stmt = select(Chat).join(ChatMember, ChatMember.chat_id == Chat.id).where(ChatMember.user_id == bot.user_id)
    if cursor is not None:
        stmt = stmt.where(Chat.id < cursor)
    chats = list(await db.scalars(stmt.order_by(Chat.id.desc()).limit(limit + 1)))
    page = chats[:limit]
    direct_ids = [chat.id for chat in page if chat.type == ChatType.direct]
    names = dict((await db.execute(select(ChatMember.chat_id, User.username).join(User, User.id == ChatMember.user_id)
        .where(ChatMember.chat_id.in_(direct_ids), ChatMember.user_id != bot.user_id))).all()) if direct_ids else {}
    return {"chats": [{"id": chat.id, "type": chat.type, "name": names.get(chat.id, chat.name), "archived": chat.archived} for chat in page],
            "next_cursor": page[-1].id if len(chats) > limit else None}


@router.get("/chats/{chat_id}/messages", response_model=MessageHistoryResponse, response_model_exclude_unset=True)
async def get_messages(chat_id: PathId, cursor: CursorId = None, limit: int = Query(50, ge=1, le=100),
                       bot: BotPrincipal = Depends(get_bot), db: AsyncSession = Depends(get_db)):
    bot.require("messages:read")
    return await MessageService(db).get_history(chat_id, bot.user_id, cursor, False, limit=limit, include_rich=False)


@router.post("/chats/{chat_id}/messages", response_model=BotSentMessageResponse, status_code=201)
async def send_message(chat_id: PathId, body: BotSendMessageRequest,
                       bot: BotPrincipal = Depends(get_bot), db: AsyncSession = Depends(get_db)):
    bot.require("messages:write")
    if body.reply_to_id is not None or body.thread_root_id is not None:
        bot.require("messages:read")
    await limit_message_writes(bot.user_id)
    # Keep response limited even for an idempotent retry of a prior send.
    result = await MessageService(db).send_message(chat_id, bot.user_id, body.content,
                                                   reply_to_id=body.reply_to_id, client_id=body.client_id,
                                                   thread_root_id=body.thread_root_id)
    if result is None:
        raise HTTPException(409, "Message not available")
    return {key: result[key] for key in ("id", "chat_id", "client_id", "created_at")} | {"deduplicated": result.get("deduplicated", False)}
