"""Single indexed ACL query for each kind of private media."""
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.models import ChatAvatar, ChatMember, ChatMessage, MediaFile, UserAvatar


class MediaAccessRepository:
    def __init__(self, db: AsyncSession):
        self.db = db

    async def lookup(self, path: str, user_id: int, generic: bool):
        url = "/media/" + path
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
                (UserAvatar.user_id == user_id) | (latest == url),
            )
        elif path.startswith("avatars/chats/"):
            access = (
                select(ChatAvatar.id)
                .join(ChatMember, ChatMember.chat_id == ChatAvatar.chat_id)
                .where(ChatAvatar.path == url, ChatMember.user_id == user_id)
            )
        else:
            visible = (
                select(ChatMessage.id)
                .join(ChatMember, ChatMember.chat_id == ChatMessage.chat_id)
                .where(
                    ChatMessage.media_id == MediaFile.id,
                    ChatMessage.is_deleted.is_(False),
                    ChatMember.user_id == user_id,
                )
                .exists()
            )
            unattached = (
                ~select(ChatMessage.id).where(ChatMessage.media_id == MediaFile.id).exists()
            )
            access = select(MediaFile.original_name if generic else MediaFile.id).where(
                MediaFile.path == url,
                visible | ((MediaFile.uploader_id == user_id) & unattached),
            )
        return await self.db.scalar(access.limit(1))
