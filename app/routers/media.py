from pathlib import Path

from fastapi import APIRouter, Depends, File, HTTPException, UploadFile
from fastapi.responses import FileResponse
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.config import settings
from app.core.database import get_db
from app.core.deps import get_current_user
from app.models import ChatAvatar, ChatMember, ChatMessage, MediaFile, UserAvatar
from app.models.user import User
from app.services.media_service import MediaService

router = APIRouter(prefix="/media", tags=["media"])


@router.post("/upload")
async def upload_media(
    file: UploadFile = File(...),
    current_user: User = Depends(get_current_user),
    db: AsyncSession = Depends(get_db),
):
    """Загрузка медиафайла (изображение или GIF)"""
    return await MediaService(db).upload(current_user.id, file)


@router.get("/{path:path}")
async def download_media(
    path: str,
    current_user: User = Depends(get_current_user),
    db: AsyncSession = Depends(get_db),
):
    root = Path(settings.MEDIA_DIR).resolve()
    target = (root / path).resolve()
    url = "/media/" + path
    if (
        not target.is_relative_to(root)
        or target.suffix.lower() not in MediaService.ALLOWED_EXTENSIONS
    ):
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
        access = select(MediaFile.id).where(
            MediaFile.path == url,
            visible | ((MediaFile.uploader_id == current_user.id) & unattached),
        )
    if not await db.scalar(access.limit(1)) or not target.is_file():
        raise HTTPException(404)
    return FileResponse(
        target,
        headers={
            "Cache-Control": "private, no-store",
            "X-Content-Type-Options": "nosniff",
        },
    )
