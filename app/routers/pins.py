from fastapi import APIRouter, Depends, Query
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.deps import get_current_user, get_db
from app.models.user import User
from app.schemas.ids import CursorId, PathId
from app.schemas.pinned_message import PinMessageRequest, PinnedMessagesResponse, PinnedMessageState
from app.services.pinned_message_service import PinnedMessageService

router = APIRouter(prefix="/chats", tags=["pinned_messages"])


@router.get("/{chat_id}/pins", response_model=PinnedMessagesResponse)
async def pinned_messages(
    chat_id: PathId,
    cursor: CursorId = None,
    limit: int = Query(50, ge=1, le=50),
    user: User = Depends(get_current_user),
    db: AsyncSession = Depends(get_db),
):
    return await PinnedMessageService(db).list_pins(chat_id, user.id, cursor, limit)


@router.get("/{chat_id}/messages/{message_id}/pinned", response_model=PinnedMessageState)
async def pinned_state(
    chat_id: PathId,
    message_id: PathId,
    user: User = Depends(get_current_user),
    db: AsyncSession = Depends(get_db),
):
    return await PinnedMessageService(db).get_state(chat_id, message_id, user.id)


@router.patch("/{chat_id}/messages/{message_id}/pinned", response_model=PinnedMessageState)
async def pin_message(
    chat_id: PathId,
    message_id: PathId,
    body: PinMessageRequest,
    user: User = Depends(get_current_user),
    db: AsyncSession = Depends(get_db),
):
    return await PinnedMessageService(db).set_state(chat_id, message_id, user.id, body.pinned)
