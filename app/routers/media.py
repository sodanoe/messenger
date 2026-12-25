import asyncio
import stat
from pathlib import Path
from time import perf_counter

from fastapi import APIRouter, Depends, File, HTTPException, Request, UploadFile
from fastapi.responses import FileResponse
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.config import settings
from app.core.database import get_db
from app.core.deps import get_current_user
from app.core.redis_client import get_redis
from app.core.rate_limit import rate_limit
from app.models import ChatAvatar, ChatMember, ChatMessage, MediaFile, UserAvatar
from app.models.user import User
from app.schemas.common import MediaResponse
from app.services.attachment import FILE_EXTENSION, attachment_name
from app.services.media_service import MediaService

router = APIRouter(prefix="/media", tags=["media"])


@router.post("/upload", response_model=MediaResponse)
async def upload_media(
    file: UploadFile = File(...),
    current_user: User = Depends(get_current_user),
    db: AsyncSession = Depends(get_db),
):
    """Загрузка медиафайла (изображение или GIF)"""
    await rate_limit(get_redis(), f"media:upload-attempts:{current_user.id}", 120)
    return await MediaService(db).upload(current_user.id, file)


@router.post("/files", response_model=MediaResponse)
async def upload_file(
    file: UploadFile = File(...),
    current_user: User = Depends(get_current_user),
    db: AsyncSession = Depends(get_db),
):
    await rate_limit(get_redis(), f"media:upload-attempts:{current_user.id}", 120)
    return await MediaService(db).upload_file(current_user.id, file)


@router.get(
    "/{path:path}",
    response_class=FileResponse,
    responses={200: {"content": {
        mime: {"schema": {"type": "string", "format": "binary"}}
        for mime in sorted(MediaService.ALLOWED_MIMES | {"application/octet-stream"})
    }}},
)
async def download_media(
    path: str,
    request: Request,
    current_user: User = Depends(get_current_user),
    db: AsyncSession = Depends(get_db),
):
    fs_started = perf_counter()

    def resolve_target():
        root = Path(settings.MEDIA_DIR).resolve()
        return root, (root / path).resolve()

    root, target = await asyncio.to_thread(resolve_target)
    fs_ms = (perf_counter() - fs_started) * 1000
    url = "/media/" + path
    generic = target.suffix.lower() == FILE_EXTENSION
    if (
        not target.is_relative_to(root)
        or (not generic and target.suffix.lower() not in MediaService.ALLOWED_EXTENSIONS)
    ):
        raise HTTPException(404)
    if generic and path.startswith("avatars/"):
        raise HTTPException(404)
    if path.startswith("avatars/users/"):
        # Текущий аватар виден в поиске, архив доступен только владельцу.
        owner = (
            select(UserAvatar.user_id)
            .where(UserAvatar.path == url)
            .limit(1)
            .scalar_subquery()
        )
        latest = (
            select(UserAvatar.path)
            .where(UserAvatar.user_id == owner)
            .order_by(UserAvatar.created_at.desc(), UserAvatar.id.desc())
            .limit(1)
            .scalar_subquery()
        )
        access = select(UserAvatar.id).where(
            UserAvatar.path == url,
            (UserAvatar.user_id == current_user.id) | (latest == url),
        )
    elif path.startswith("avatars/chats/"):
        access = (
            select(ChatAvatar.id)
            .join(ChatMember, ChatMember.chat_id == ChatAvatar.chat_id)
            .where(ChatAvatar.path == url, ChatMember.user_id == current_user.id)
        )
    else:
        visible = (
            select(ChatMessage.id)
            .join(ChatMember, ChatMember.chat_id == ChatMessage.chat_id)
            .where(
                ChatMessage.media_id == MediaFile.id,
                ChatMessage.is_deleted.is_(False),
                ChatMember.user_id == current_user.id,
            )
            .exists()
        )
        unattached = (
            ~select(ChatMessage.id).where(ChatMessage.media_id == MediaFile.id).exists()
        )
        access = select(MediaFile.original_name if generic else MediaFile.id).where(
            MediaFile.path == url,
            visible | ((MediaFile.uploader_id == current_user.id) & unattached),
        )
    # This endpoint is strictly read-only. Release the pooled connection
    # before streaming; the request-scoped dependency otherwise retains it.
    acl_started = perf_counter()
    try:
        allowed = await db.scalar(access.limit(1))
    finally:
        await db.rollback()
    acl_ms = (perf_counter() - acl_started) * 1000
    if not allowed:
        raise HTTPException(404)

    fs_started = perf_counter()
    try:
        file_stat = await asyncio.to_thread(target.stat)
    except OSError:
        raise HTTPException(404) from None
    if not stat.S_ISREG(file_stat.st_mode):
        raise HTTPException(404)
    fs_ms += (perf_counter() - fs_started) * 1000
    timing = ", ".join((
        f"session;dur={getattr(request.state, 'auth_session_ms', 0):.2f}",
        f"user;dur={getattr(request.state, 'auth_user_ms', 0):.2f}",
        f"acl;dur={acl_ms:.2f}",
        f"file;dur={fs_ms:.2f}",
    ))
    return FileResponse(
        target,
        stat_result=file_stat,
        **({"filename": attachment_name(allowed), "media_type": "application/octet-stream",
            "content_disposition_type": "attachment"} if generic else {}),
        headers={
            "Cache-Control": "private, no-store",
            "X-Content-Type-Options": "nosniff",
            "Server-Timing": timing,
        },
    )
