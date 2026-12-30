"""Single indexed ACL query for each kind of private media."""
from app.repositories.message_attachment_repo import media_reference
from sqlalchemy import case, literal, select
from sqlalchemy.ext.asyncio import AsyncSession

from app.models import ChatAvatar, ChatMember, ChatMessage, MediaBlob, MediaFile, UserAvatar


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
            access = select(UserAvatar.path, literal(None), literal(None), literal(None)).where(
                UserAvatar.path == url,
                (UserAvatar.user_id == user_id) | (latest == url),
            )
        elif path.startswith("avatars/chats/"):
            access = (
                select(ChatAvatar.path, literal(None), literal(None), literal(None))
                .join(ChatMember, ChatMember.chat_id == ChatAvatar.chat_id)
                .where(ChatAvatar.path == url, ChatMember.user_id == user_id)
            )
        else:
            visible = (
                select(ChatMessage.id)
                .join(ChatMember, ChatMember.chat_id == ChatMessage.chat_id)
                .where(
                    media_reference(),
                    ChatMessage.is_deleted.is_(False),
                    ChatMember.user_id == user_id,
                )
                .exists()
            )
            unattached = (
                ~select(ChatMessage.id).where(media_reference()).exists()
            )
            # Keep the public logical URL as the ACL key; only after authorization
            # select the managed physical target. Unknown blob references fail closed.
            physical = case((MediaFile.blob_id.is_(None), MediaFile.path), else_=MediaBlob.path)
            access = select(physical, MediaFile.original_name if generic else literal(None), MediaFile.blob_id, MediaFile.uploader_id).outerjoin(
                MediaBlob, MediaBlob.id == MediaFile.blob_id,
            ).where(
                MediaFile.path == url,
                visible | ((MediaFile.uploader_id == user_id) & unattached),
            )
        return (await self.db.execute(access.limit(1))).first()
