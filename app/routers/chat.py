from fastapi import APIRouter, Depends, File, HTTPException, Query, UploadFile, status
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.deps import get_current_user, get_db, get_message_writer
from app.core.redis_client import get_redis
from app.core.rate_limit import rate_limit
from app.models.user import User
from app.schemas.text import NO_NUL_PATTERN
from app.schemas.ids import PathId, CursorId
from app.repositories.chat.member_repo import MemberRepo
from app.schemas.chat import (
    ChatArchiveRequest, ChatFavoriteRequest, ChatUnreadRequest, ChatListResponse, ChatFilesResponse, CreateDirectChatRequest, CreateGroupChatRequest,
    DirectChatCreatedResponse, DirectChatVisibilityRequest, DirectMessageRequest, GalleryResponse, GroupChatCreatedResponse,
    SentMessageResponse, RenameGroupRequest, ManualUnreadResponse,
)
from app.schemas.common import AvatarResponse, AvatarUploadResponse
from app.schemas.notifications import ChatNotificationRequest, ChatNotificationResponse
from app.services.notification_preferences import NotificationPreferences
from app.repositories.media_repo import MediaRepository
from app.services.avatar_service import AvatarService
from app.services.chat_service import ChatService
from app.services.direct_message_service import DirectMessageService
from app.ws.pubsub import publish_to_many

router = APIRouter(prefix="/chats", tags=["chats"])


async def require_member(
    chat_id: PathId,
    current_user: User = Depends(get_current_user),
    db: AsyncSession = Depends(get_db),
):
    if not await MemberRepo(db).get_single_member(chat_id, current_user.id):
        raise HTTPException(403, "Not a member")


@router.get("/{chat_id}/media", dependencies=[Depends(require_member)], response_model=GalleryResponse)
async def gallery(
    chat_id: PathId, cursor: CursorId = None, limit: int = Query(100, ge=1, le=100),
    current_user: User = Depends(get_current_user),
    db: AsyncSession = Depends(get_db)
):
    rows = await MediaRepository(db).gallery(chat_id, current_user.id, cursor, limit + 1)
    message_ids = list(dict.fromkeys(row.id for row in rows))
    page = set(message_ids[:limit])
    return {
        "media": [{"id": row.id, "url": row.path, "attachment_id": row.attachment_id}
                  for row in rows if row.id in page],
        "next_cursor": message_ids[limit - 1] if len(message_ids) > limit else None,
    }


@router.get("/{chat_id}/files", dependencies=[Depends(require_member)], response_model=ChatFilesResponse)
async def conversation_files(
    chat_id: PathId,
    cursor: CursorId = None,
    limit: int = Query(50, ge=1, le=100),
    q: str = Query("", max_length=128, pattern=NO_NUL_PATTERN),
    current_user: User = Depends(get_current_user),
    db: AsyncSession = Depends(get_db),
):
    rows = await MediaRepository(db).list_files(chat_id, current_user.id, cursor, limit + 1, q.strip())
    return {
        "files": [
            {"message_id": row.message_id, "thread_root_id": row.thread_root_id, "sender_username": row.sender_username,
             "created_at": row.created_at, "attachment": {"url": row.path, "name": row.original_name, "size": row.size}}
            for row in rows[:limit]
        ],
        "next_cursor": rows[limit - 1].message_id if len(rows) > limit else None,
    }


def get_chat_service(db: AsyncSession = Depends(get_db)) -> ChatService:
    return ChatService(db)


def get_avatar_service(db: AsyncSession = Depends(get_db)) -> AvatarService:
    return AvatarService(db)


@router.post("/direct", status_code=status.HTTP_201_CREATED, response_model=DirectChatCreatedResponse)
async def create_direct_chat(
    body: CreateDirectChatRequest,
    current_user: User = Depends(get_current_user),
    service: ChatService = Depends(get_chat_service),
):
    chat = await service.create_direct_chat(current_user.id, body.user_id)
    return {"id": chat.id, "type": chat.type, "created_at": chat.created_at}


@router.post("/direct/messages", status_code=status.HTTP_201_CREATED, response_model=SentMessageResponse, response_model_exclude_unset=True)
async def send_direct_message(
    body: DirectMessageRequest,
    current_user: User = Depends(get_message_writer),
    db: AsyncSession = Depends(get_db),
):
    return await DirectMessageService(db).send(
        current_user.id, body.user_id, body.content or "", body.media_id, body.client_id,
        **({"media_ids": body.media_ids} if body.media_ids is not None else {}),
    )


@router.post("/group", status_code=status.HTTP_201_CREATED, response_model=GroupChatCreatedResponse)
async def create_group_chat(
    body: CreateGroupChatRequest,
    current_user: User = Depends(get_current_user),
    service: ChatService = Depends(get_chat_service),
):
    group = await service.create_group_chat(body.name, current_user.id, body.member_ids)
    return {
        "id": group.id,
        "type": group.type,
        "name": group.name,
        "created_at": group.created_at,
    }


@router.get("/", status_code=status.HTTP_200_OK, response_model=ChatListResponse, response_model_exclude_unset=True)
async def get_user_chats(
    current_user: User = Depends(get_current_user),
    service: ChatService = Depends(get_chat_service),
):
    chats = await service.get_user_chats_list(current_user.id)
    return {"chats": chats}


@router.patch("/{chat_id}/unread", response_model=ManualUnreadResponse)
async def set_chat_unread(
    chat_id: PathId,
    body: ChatUnreadRequest,
    current_user: User = Depends(get_current_user),
    service: ChatService = Depends(get_chat_service),
):
    return await service.set_manual_unread(chat_id, current_user.id, body.unread)


@router.patch("/{chat_id}/favorite", status_code=status.HTTP_204_NO_CONTENT)
async def set_chat_favorite(
    chat_id: PathId,
    body: ChatFavoriteRequest,
    current_user: User = Depends(get_current_user),
    service: ChatService = Depends(get_chat_service),
):
    await service.set_favorite(chat_id, current_user.id, body.favorite)


@router.patch("/{chat_id}/notifications", response_model=ChatNotificationResponse)
async def update_chat_notification_preference(
    chat_id: PathId,
    body: ChatNotificationRequest,
    current_user: User = Depends(get_current_user),
    db: AsyncSession = Depends(get_db),
):
    return await NotificationPreferences(db).set_chat(chat_id, current_user.id, body.muted, body.if_unset)


@router.patch("/{chat_id}/archive", status_code=status.HTTP_204_NO_CONTENT)
async def set_chat_archive(
    chat_id: PathId,
    body: ChatArchiveRequest,
    current_user: User = Depends(get_current_user),
    service: ChatService = Depends(get_chat_service),
):
    await service.set_archived(chat_id, current_user.id, body.archived)


@router.patch("/{chat_id}/name", status_code=status.HTTP_204_NO_CONTENT)
async def rename_group(
    chat_id: PathId,
    body: RenameGroupRequest,
    current_user: User = Depends(get_current_user),
    service: ChatService = Depends(get_chat_service),
):
    await service.rename_group(chat_id, current_user.id, body.name.strip())


@router.patch("/{chat_id}/visibility", status_code=status.HTTP_204_NO_CONTENT)
async def set_direct_chat_visibility(
    chat_id: PathId,
    body: DirectChatVisibilityRequest,
    current_user: User = Depends(get_current_user),
    service: ChatService = Depends(get_chat_service),
):
    await service.set_direct_visibility(chat_id, current_user.id, body.hidden)


@router.delete("/{chat_id}", status_code=status.HTTP_204_NO_CONTENT,
               summary="Close a direct chat personally, or delete a group as administrator",
               description="Direct dialogs are hidden only for the caller; history and membership are preserved. "
                           "Group deletion remains permanent and requires group administrator rights.")
async def delete_chat(
    chat_id: PathId,
    current_user: User = Depends(get_current_user),
    service: ChatService = Depends(get_chat_service),
):
    await service.delete_chat(chat_id, current_user.id)


# ---------------------------------------------------------------------------
# Avatar endpoints
# ---------------------------------------------------------------------------


@router.post("/{chat_id}/avatar", status_code=status.HTTP_201_CREATED, response_model=AvatarUploadResponse)
async def upload_chat_avatar(
    chat_id: PathId,
    file: UploadFile = File(...),
    current_user: User = Depends(get_current_user),
    chat_service: ChatService = Depends(get_chat_service),
    avatar_service: AvatarService = Depends(get_avatar_service),
):
    await chat_service.require_group_write(chat_id, current_user.id)
    await rate_limit(get_redis(), f"media:upload-attempts:{current_user.id}", 120)
    avatar = await avatar_service.upload_chat_avatar(chat_id, file)
    await publish_to_many(
        await chat_service.members.get_member_ids(chat_id),
        {"type": "chat_updated", "chat_id": chat_id},
    )
    return avatar


@router.get("/{chat_id}/avatar", dependencies=[Depends(require_member)], response_model=AvatarResponse)
async def get_chat_avatar(
    chat_id: PathId,
    avatar_service: AvatarService = Depends(get_avatar_service),
):
    avatar = await avatar_service.get_current_chat_avatar(chat_id)
    if avatar is None:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="No avatar")
    return {"id": avatar.id, "url": avatar.path, "created_at": avatar.created_at}


@router.get("/{chat_id}/avatar/history", dependencies=[Depends(require_member)], response_model=list[AvatarResponse])
async def get_chat_avatar_history(
    chat_id: PathId,
    avatar_service: AvatarService = Depends(get_avatar_service),
):
    avatars = await avatar_service.get_chat_avatar_history(chat_id)
    return [{"id": a.id, "url": a.path, "created_at": a.created_at} for a in avatars]


@router.delete("/{chat_id}/avatar/{avatar_id}", status_code=status.HTTP_204_NO_CONTENT)
async def delete_chat_avatar(
    chat_id: PathId,
    avatar_id: PathId,
    current_user: User = Depends(get_current_user),
    chat_service: ChatService = Depends(get_chat_service),
    avatar_service: AvatarService = Depends(get_avatar_service),
):
    await chat_service.require_group_write(chat_id, current_user.id)
    await avatar_service.delete_chat_avatar(avatar_id, chat_id)
    await publish_to_many(
        await chat_service.members.get_member_ids(chat_id),
        {"type": "chat_updated", "chat_id": chat_id},
    )
