"""Attachment reference semantics shared across reads, cleanup and send."""
from sqlalchemy import or_, select

from app.models.chat import ChatMessage
from app.models.media_file import MediaFile
from app.models.message_attachment import MessageAttachment


def media_reference():
    """Correlate the outer message and media file, without multiplying rows."""
    return or_(
        ChatMessage.media_id == MediaFile.id,
        select(MessageAttachment.message_id).where(
            MessageAttachment.message_id == ChatMessage.id,
            MessageAttachment.media_id == MediaFile.id,
        ).correlate(ChatMessage, MediaFile).exists(),
    )


def descriptor(media_id, path, original_name, size):
    return {"id": media_id, "url": path, "original_name": original_name, "size": size}


class MessageAttachmentRepo:
    def __init__(self, db):
        self.db = db

    def add(self, message_id: int, ids: list[int]):
        self.db.add_all([MessageAttachment(message_id=message_id, position=i, media_id=mid)
                         for i, mid in enumerate(ids[1:], 1)])

    async def additional(self, message_ids: list[int]):
        result = {}
        if message_ids:
            rows = await self.db.execute(
                select(MessageAttachment.message_id, MediaFile)
                .join(MediaFile, MediaFile.id == MessageAttachment.media_id)
                .where(MessageAttachment.message_id.in_(message_ids))
                .order_by(MessageAttachment.message_id, MessageAttachment.position)
            )
            for message_id, media in rows:
                result.setdefault(message_id, []).append(media)
        return result

    async def ids(self, message):
        extras = await self.additional([message.id])
        return ([message.media_id] if message.media_id is not None else []) + [
            file.id for file in extras.get(message.id, [])
        ]
