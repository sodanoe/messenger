from fastapi import APIRouter, Depends, Query
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.deps import get_current_user, get_db
from app.models.user import User
from app.schemas.ids import CursorId, PathId
from app.schemas.saved_message import SaveMessageRequest, SavedMessagesResponse, SavedMessageState
from app.services.saved_message_service import SavedMessageService

router = APIRouter(tags=["saved_messages"])


@router.get("/saved/", response_model=SavedMessagesResponse)
async def saved_messages(
    cursor: CursorId = None,
    limit: int = Query(50, ge=1, le=100),
    user: User = Depends(get_current_user),
    db: AsyncSession = Depends(get_db),
):
    return await SavedMessageService(db).list_saved(user.id, cursor, limit)


@router.get("/chats/{chat_id}/messages/{message_id}/saved", response_model=SavedMessageState)
async def saved_state(
    chat_id: PathId,
    message_id: PathId,
    user: User = Depends(get_current_user),
    db: AsyncSession = Depends(get_db),
):
    return await SavedMessageService(db).get_state(chat_id, message_id, user.id)


@router.patch("/chats/{chat_id}/messages/{message_id}/saved", response_model=SavedMessageState)
async def save_message(
    chat_id: PathId,
    message_id: PathId,
    body: SaveMessageRequest,
    user: User = Depends(get_current_user),
    db: AsyncSession = Depends(get_db),
):
    return await SavedMessageService(db).set_state(chat_id, message_id, user.id, body.saved)
