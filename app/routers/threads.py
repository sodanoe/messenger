from fastapi import APIRouter, Depends, Query, status
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.deps import get_current_user, get_db
from app.models.user import User
from app.schemas.ids import PathId, CursorId
from app.schemas.thread import FollowedThreadListResponse, ThreadFollowRequest, ThreadReadRequest, ThreadReadResponse
from app.services.thread_service import ThreadService

router = APIRouter(tags=["threads"])


@router.get("/threads/following", response_model=FollowedThreadListResponse)
async def followed_threads(
    cursor: CursorId = None,
    limit: int = Query(50, ge=1, le=100),
    user: User = Depends(get_current_user),
    db: AsyncSession = Depends(get_db),
):
    return await ThreadService(db).list_followed(user.id, cursor, limit)


@router.patch("/chats/{chat_id}/threads/{root_id}/follow", status_code=status.HTTP_204_NO_CONTENT)
async def set_thread_follow(
    chat_id: PathId,
    root_id: PathId,
    body: ThreadFollowRequest,
    user: User = Depends(get_current_user),
    db: AsyncSession = Depends(get_db),
):
    await ThreadService(db).set_follow(chat_id, root_id, user.id, body.following)


@router.post("/chats/{chat_id}/threads/{root_id}/read", response_model=ThreadReadResponse)
async def read_thread(
    chat_id: PathId,
    root_id: PathId,
    body: ThreadReadRequest,
    user: User = Depends(get_current_user),
    db: AsyncSession = Depends(get_db),
):
    return await ThreadService(db).mark_read(chat_id, root_id, user.id, body.message_id)
