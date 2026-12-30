from typing import Literal

from fastapi import APIRouter, Depends, Query, status
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.deps import get_current_user, get_db, get_message_writer
from app.models.user import User
from app.schemas.ids import PathId, CursorId
from app.schemas.chat import (
    EditMessageRequest, MessageChangesResponse, MessageHistoryResponse, MessageLocationResponse, OkResponse,
    ReadRequest, ReadResponse, SendMessageRequest, SentMessageResponse, ThreadHistoryResponse, ThreadListResponse,
)
from app.services.message_service import MessageService

router = APIRouter(prefix="/chats", tags=["messages"])


def get_message_service(db: AsyncSession = Depends(get_db)) -> MessageService:
    return MessageService(db)


@router.get("/{chat_id}/messages", response_model=MessageHistoryResponse, response_model_exclude_unset=True)
async def get_history(
    chat_id: PathId,
    cursor: CursorId = None,
    mark_read: bool = True,
    scope: Literal["all", "timeline"] = "all",
    limit: int = Query(50, ge=1, le=100),
    current_user: User = Depends(get_current_user),
    service: MessageService = Depends(get_message_service),
):
    return await service.get_history(chat_id, current_user.id, cursor, mark_read, limit=limit, timeline_only=scope == "timeline")


@router.get("/{chat_id}/messages/{message_id}/location", response_model=MessageLocationResponse)
async def locate_message(
    chat_id: PathId,
    message_id: PathId,
    current_user: User = Depends(get_current_user),
    service: MessageService = Depends(get_message_service),
):
    return await service.locate_message(chat_id, current_user.id, message_id)


@router.get("/{chat_id}/threads/", response_model=ThreadListResponse, response_model_exclude_unset=True)
async def list_threads(
    chat_id: PathId,
    cursor: CursorId = None,
    limit: int = Query(50, ge=1, le=100),
    current_user: User = Depends(get_current_user),
    service: MessageService = Depends(get_message_service),
):
    return await service.list_threads(chat_id, current_user.id, cursor, limit)


@router.get("/{chat_id}/threads/{root_id}/messages", response_model=ThreadHistoryResponse, response_model_exclude_unset=True)
async def get_thread(
    chat_id: PathId,
    root_id: PathId,
    cursor: CursorId = None,
    limit: int = Query(50, ge=1, le=100),
    current_user: User = Depends(get_current_user),
    service: MessageService = Depends(get_message_service),
):
    return await service.get_thread(chat_id, current_user.id, root_id, cursor, limit)


@router.get("/{chat_id}/changes", response_model=MessageChangesResponse, response_model_exclude_unset=True)
async def changes(
    chat_id: PathId,
    after: int = Query(ge=0, le=2**63 - 1),
    through: int | None = Query(None, ge=0, le=2**63 - 1),
    limit: int = Query(50, ge=1, le=100),
    current_user: User = Depends(get_current_user),
    service: MessageService = Depends(get_message_service),
):
    return await service.changes(chat_id, current_user.id, after, through, limit=limit)


@router.post("/{chat_id}/read", response_model=ReadResponse, response_model_exclude_unset=True)
async def mark_read(
    chat_id: PathId,
    body: ReadRequest,
    current_user: User = Depends(get_current_user),
    service: MessageService = Depends(get_message_service),
):
    return await service.mark_read(
        chat_id, current_user.id, body.message_id,
        manual_unread_token=body.manual_unread_token,
        clear_legacy_marker="manual_unread_token" not in body.model_fields_set,
    )


@router.post("/{chat_id}/messages", status_code=status.HTTP_201_CREATED, response_model=SentMessageResponse, response_model_exclude_unset=True)
async def send_message(
    chat_id: PathId,
    body: SendMessageRequest,
    current_user: User = Depends(get_message_writer),
    service: MessageService = Depends(get_message_service),
):
    return await service.send_message(
        chat_id,
        current_user.id,
        body.content,
        body.media_id,
        body.reply_to_id,
        body.client_id,
        body.thread_root_id,
        **({"media_ids": body.media_ids} if body.media_ids is not None else {}),
    )


@router.delete(
    "/{chat_id}/messages/{message_id}",
    status_code=status.HTTP_204_NO_CONTENT,
)
async def delete_message(
    chat_id: PathId,
    message_id: PathId,
    current_user: User = Depends(get_message_writer),
    service: MessageService = Depends(get_message_service),
):
    await service.delete_message(chat_id, current_user.id, message_id)


@router.put("/{chat_id}/messages/{message_id}", response_model=OkResponse)
async def edit_message(
    chat_id: PathId,
    message_id: PathId,
    body: EditMessageRequest,
    current_user: User = Depends(get_message_writer),
    service: MessageService = Depends(get_message_service),
):
    await service.edit_message(chat_id, current_user.id, message_id, body.new_content, body.expected_content)
    return {"ok": True}
