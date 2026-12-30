from datetime import datetime, timezone

from fastapi import APIRouter, Depends, File, HTTPException, Query, Response, UploadFile, status
from pydantic import BaseModel, ConfigDict, Field, StrictBool, field_validator
from redis.exceptions import RedisError
import logging
from sqlalchemy import select
from sqlalchemy.exc import IntegrityError
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.config import settings
from app.core.database import get_db
from app.core.deps import get_current_user
from app.core.redis_client import get_redis
from app.services.password_recovery_store import recovery_key
from app.core.server_roles import is_primary_admin, is_server_admin
from app.core.rate_limit import rate_limit
from app.models import ChatMember
from app.models.user import User
from app.repositories.contact_repo import ContactRepository
from app.schemas.text import NO_NUL_PATTERN
from app.schemas.ids import PathId
from app.schemas.identity import normalize_username
from app.schemas.common import (
    FontSize, AvatarResponse, AvatarUploadResponse, BlockedUserResponse, UserDirectoryResponse, UserProfileResponse, UserSearchResponse,
)
from app.schemas.notifications import (
    DndPreferencesResponse, NotificationPreferenceRequest, NotificationPreferenceResponse,
    ScheduledDndRequest, ScheduledDndResponse, TemporaryDndRequest, TemporaryDndResponse,
)
from app.services.notification_preferences import NotificationPreferences, user_schedule
from app.services.avatar_service import AvatarService
from app.services.contact_service import ContactService
from app.services.user_service import UserService
from app.services.user_directory import UserDirectoryService
from app.ws.pubsub import publish_to_many

from app.services.giphy_settings import GiphyPublicStatus, GiphyConsentRequest, GiphyBrowserKey, giphy_public_status, giphy_browser_key

router = APIRouter(prefix="/users", tags=["users"])


async def notify_profile(db: AsyncSession, user_id: int) -> None:
    own = select(ChatMember.chat_id).where(ChatMember.user_id == user_id)
    recipients = await db.scalars(
        select(ChatMember.user_id).where(ChatMember.chat_id.in_(own)).distinct()
    )
    await publish_to_many(
        list(recipients), {"type": "profile_updated", "user_id": user_id}
    )


def get_avatar_service(db: AsyncSession = Depends(get_db)) -> AvatarService:
    return AvatarService(db)


def get_user_service(db: AsyncSession = Depends(get_db)) -> UserService:
    return UserService(db)


@router.get("/me", response_model=UserProfileResponse)
async def get_me(
    current_user: User = Depends(get_current_user), db: AsyncSession = Depends(get_db)
):
    avatar = await AvatarService(db).get_current_user_avatar(current_user.id)
    async with get_redis().pipeline(transaction=False) as pipe:
        pipe.get(f"profile:status:{current_user.id}")
        pipe.exists(recovery_key(current_user.id))
        status_text, recovery_pending = await pipe.execute()
    return {
        "id": current_user.id,
        "username": current_user.username,
        "last_seen": current_user.last_seen,
        "show_last_seen": current_user.show_last_seen,
        "font_size": current_user.font_size,
        "notification_level": current_user.notification_level,
        "dnd_until": current_user.dnd_until,
        "dnd_schedule": user_schedule(current_user),
        "dnd_server_time": datetime.now(timezone.utc),
        "recovery_requested_at": current_user.recovery_requested_at,
        "recovery_used_at": current_user.recovery_used_at,
        "recovery_pending": bool(recovery_pending),
        "avatar_url": avatar.path if avatar else None,
        "avatar_id": avatar.id if avatar else None,
        "is_admin": is_server_admin(current_user),
        "can_manage_roles": is_primary_admin(current_user),
        "status": status_text or "",
    }


@router.get("/me/giphy", response_model=GiphyPublicStatus)
async def read_giphy_status(response: Response, current_user: User = Depends(get_current_user)):
    redis = get_redis()
    await rate_limit(redis, f"giphy:status:{current_user.id}", 30)
    response.headers["Cache-Control"] = "private, no-store"
    return await giphy_public_status(redis)


@router.post("/me/giphy/consent", response_model=GiphyBrowserKey)
async def accept_giphy_disclosure(
    body: GiphyConsentRequest, response: Response, current_user: User = Depends(get_current_user),
):
    redis = get_redis()
    await rate_limit(redis, f"giphy:consent:{current_user.id}", 10)
    response.headers["Cache-Control"] = "private, no-store"
    return await giphy_browser_key(redis)


class AppearancePreference(BaseModel):
    model_config = ConfigDict(extra="forbid")
    font_size: FontSize


@router.get("/me/appearance", response_model=AppearancePreference)
async def get_appearance_preference(response: Response, current_user: User = Depends(get_current_user)):
    response.headers["Cache-Control"] = "private, no-store"
    return {"font_size": current_user.font_size}


@router.patch("/me/appearance", response_model=AppearancePreference)
async def update_appearance_preference(
    body: AppearancePreference, response: Response,
    current_user: User = Depends(get_current_user), db: AsyncSession = Depends(get_db),
):
    response.headers["Cache-Control"] = "private, no-store"
    await rate_limit(get_redis(), f"appearance:write:{current_user.id}", 20)
    current_user.font_size = body.font_size
    await db.commit()
    try:
        await publish_to_many([current_user.id], {
            "type": "appearance_preferences_updated", "user_id": current_user.id,
        })
    except RedisError:
        logging.getLogger(__name__).exception("Appearance preference saved but live refresh failed")
    return {"font_size": body.font_size}


class PresencePrivacy(BaseModel):
    model_config = ConfigDict(extra="forbid")
    show_last_seen: StrictBool


@router.patch("/me/presence", response_model=PresencePrivacy)
async def update_presence_privacy(
    body: PresencePrivacy,
    current_user: User = Depends(get_current_user),
    db: AsyncSession = Depends(get_db),
):
    current_user.show_last_seen = body.show_last_seen
    await db.commit()
    try:
        # No timestamp or setting value in WS traffic. Recipients refetch the
        # currently authorized value; the user's own devices refetch settings.
        peers = await ContactRepository(db).mutual_ids(current_user.id)
        await publish_to_many([current_user.id, *peers], {
            "type": "presence_privacy_updated", "user_id": current_user.id,
        })
    except RedisError:
        logging.getLogger(__name__).exception("Presence preference saved but live refresh failed")
    return {"show_last_seen": current_user.show_last_seen}


@router.get("/me/notifications", response_model=NotificationPreferenceResponse)
async def get_notification_preference(current_user: User = Depends(get_current_user)):
    return {"notification_level": current_user.notification_level}


@router.patch("/me/notifications", response_model=NotificationPreferenceResponse)
async def update_notification_preference(
    body: NotificationPreferenceRequest,
    current_user: User = Depends(get_current_user),
    db: AsyncSession = Depends(get_db),
):
    return await NotificationPreferences(db).set_account(current_user.id, body.level, body.if_unset)


@router.get("/me/dnd", response_model=DndPreferencesResponse)
async def get_temporary_dnd(response: Response, current_user: User = Depends(get_current_user)):
    response.headers["Cache-Control"] = "private, no-store"
    return {"dnd_until": current_user.dnd_until, "dnd_schedule": user_schedule(current_user),
            "dnd_server_time": datetime.now(timezone.utc)}


@router.patch("/me/dnd", response_model=TemporaryDndResponse)
async def update_temporary_dnd(
    body: TemporaryDndRequest, response: Response,
    current_user: User = Depends(get_current_user), db: AsyncSession = Depends(get_db),
):
    await rate_limit(get_redis(), f"dnd:write:{current_user.id}", 20)
    response.headers["Cache-Control"] = "private, no-store"
    return await NotificationPreferences(db).set_temporary_dnd(current_user.id, body.minutes)


@router.patch("/me/dnd/schedule", response_model=ScheduledDndResponse)
async def update_dnd_schedule(
    body: ScheduledDndRequest, response: Response,
    current_user: User = Depends(get_current_user), db: AsyncSession = Depends(get_db),
):
    await rate_limit(get_redis(), f"dnd:schedule:write:{current_user.id}", 20)
    response.headers["Cache-Control"] = "private, no-store"
    return await NotificationPreferences(db).set_schedule(current_user.id, body.schedule)


class ProfileUpdate(BaseModel):
    username: str = Field(min_length=3, max_length=64)
    status: str = Field(default="", max_length=160)

    @field_validator("username")
    @classmethod
    def valid_username(cls, value: str) -> str:
        return normalize_username(value)


@router.patch("/me", response_model=UserProfileResponse)
async def update_profile(
    body: ProfileUpdate,
    current_user: User = Depends(get_current_user),
    db: AsyncSession = Depends(get_db),
):
    name = body.username
    if current_user.username != name:
        if settings.ADMIN_USERNAME in (current_user.username, name):
            raise HTTPException(403, "Имя администратора зарезервировано")
        current_user.username = name
        try:
            await db.commit()
        except IntegrityError:
            await db.rollback()
            raise HTTPException(409, "Имя уже занято")
        await db.refresh(current_user)
    await get_redis().set(f"profile:status:{current_user.id}", body.status.strip())
    await notify_profile(db, current_user.id)
    return await get_me(current_user, db)


@router.get("/directory", response_model=UserDirectoryResponse, response_model_exclude_unset=True)
async def directory(
    q: str = Query(default="", max_length=64, pattern=NO_NUL_PATTERN),
    cursor: str | None = Query(default=None, min_length=1, max_length=64, pattern=NO_NUL_PATTERN),
    limit: int = Query(default=50, ge=1, le=100),
    current_user: User = Depends(get_current_user),
    db: AsyncSession = Depends(get_db),
):
    return await UserDirectoryService(db).list(current_user.id, q.strip(), cursor, limit)


@router.get("/search", response_model=list[UserSearchResponse], response_model_exclude_unset=True)
async def search_users(
    q: str = Query(min_length=1, max_length=64, pattern=NO_NUL_PATTERN),
    current_user: User = Depends(get_current_user),
    db: AsyncSession = Depends(get_db),
):
    return await ContactService(db).search_users(current_user.id, q)


@router.get("/me/blocked", response_model=list[BlockedUserResponse])
async def list_my_blocks(
    current_user: User = Depends(get_current_user),
    db: AsyncSession = Depends(get_db),
):
    return await ContactService(db).list_blocked_users(current_user.id)


@router.post("/{user_id}/block", status_code=204)
async def block_user(
    user_id: PathId,
    current_user: User = Depends(get_current_user),
    db: AsyncSession = Depends(get_db),
):
    await ContactService(db).block_user(current_user.id, user_id)


@router.delete("/{user_id}/block", status_code=204)
async def unblock_user(
    user_id: PathId,
    current_user: User = Depends(get_current_user),
    db: AsyncSession = Depends(get_db),
):
    await ContactService(db).unblock_user(current_user.id, user_id)


@router.delete("/me", status_code=204)
async def delete_account(
    current_user: User = Depends(get_current_user),
    service: UserService = Depends(get_user_service),
):
    if current_user.username == settings.ADMIN_USERNAME:
        raise HTTPException(403, "Administrator account cannot be deleted")
    await service.delete_account(current_user.id)


# ---------------------------------------------------------------------------
# Avatar endpoints
# ---------------------------------------------------------------------------


@router.post("/me/avatar", status_code=status.HTTP_201_CREATED, response_model=AvatarUploadResponse)
async def upload_my_avatar(
    file: UploadFile = File(...),
    current_user: User = Depends(get_current_user),
    service: AvatarService = Depends(get_avatar_service),
):
    await rate_limit(get_redis(), f"media:upload-attempts:{current_user.id}", 120)
    avatar = await service.upload_user_avatar(current_user.id, file)
    await notify_profile(service.db, current_user.id)
    return avatar


@router.get("/me/avatar", response_model=AvatarResponse)
async def get_my_avatar(
    current_user: User = Depends(get_current_user),
    service: AvatarService = Depends(get_avatar_service),
):
    avatar = await service.get_current_user_avatar(current_user.id)
    if avatar is None:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="No avatar")
    return {"id": avatar.id, "url": avatar.path, "created_at": avatar.created_at}


@router.get("/me/avatar/history", response_model=list[AvatarResponse])
async def get_my_avatar_history(
    current_user: User = Depends(get_current_user),
    service: AvatarService = Depends(get_avatar_service),
):
    avatars = await service.get_user_avatar_history(current_user.id)
    return [{"id": a.id, "url": a.path, "created_at": a.created_at} for a in avatars]


@router.delete("/me/avatar/{avatar_id}", status_code=status.HTTP_204_NO_CONTENT)
async def delete_my_avatar(
    avatar_id: PathId,
    current_user: User = Depends(get_current_user),
    service: AvatarService = Depends(get_avatar_service),
):
    await service.delete_user_avatar(avatar_id, current_user.id)
    await notify_profile(service.db, current_user.id)


@router.get("/{user_id}/avatar", response_model=AvatarResponse)
async def get_user_avatar(
    user_id: PathId,
    current_user: User = Depends(get_current_user),
    service: AvatarService = Depends(get_avatar_service),
):
    avatar = await service.get_current_user_avatar(user_id)
    if avatar is None:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="No avatar")
    return {"id": avatar.id, "url": avatar.path, "created_at": avatar.created_at}
