"""Render already authorized history, thread and delivery rows.

This layer performs no permission decisions. MessageService checks access before
selecting any rows passed here. Batch queries avoid per-message lookups.
"""
import asyncio

from sqlalchemy.ext.asyncio import AsyncSession

from app.crypto.service import async_decrypt_safe
from app.models.chat import ChatType
from app.schemas.rich import RICH_FORMAT
from app.services.rich_message import render_message_content
from app.repositories.chat.mention_repo import MentionRepo
from app.repositories.chat.message_repo import MessageRepo
from app.repositories.chat.reaction_repo import ReactionRepo
from app.services.attachment import attachment_fields
from app.repositories.message_attachment_repo import MessageAttachmentRepo, descriptor
from app.services.reaction_presenter import render_reactions

REPLY_PREVIEW_LEN = 120


async def decrypt_preview(content_encrypted: str | None) -> str:
    return (await async_decrypt_safe(content_encrypted))[:REPLY_PREVIEW_LEN]


class MessageRenderer:
    def __init__(self, db: AsyncSession):
        self.messages = MessageRepo(db)
        self.attachments = MessageAttachmentRepo(db)
        self.mentions = MentionRepo(db)
        self.reactions = ReactionRepo(db)

    async def render(self, rows, *, thread_counts: dict[int, int] | None = None, include_rich: bool = True) -> list[dict]:
        """Use a complete anchor-to-count snapshot when the caller already read one."""
        if not rows:
            return []
        reactions = await render_reactions(self.reactions, [row[0].id for row in rows])
        mentions_by_message = await self.mentions.for_messages([row[0].id for row in rows])
        contents, replies = await self._decrypt_history_rows(rows, mentions_by_message, include_rich=include_rich)
        messages = self._assemble_messages(rows, contents, replies, reactions, include_rich=include_rich)
        if thread_counts is None:
            roots = [row[0].id for row in rows if row[0].thread_root_id is None]
            thread_counts = await self.messages.thread_counts(rows[0][0].chat_id, roots)
        extras = await self.attachments.additional([row[0].id for row in rows])
        for item, row in zip(messages, rows):
            attached = []
            if getattr(row[0], "media_id", None) is not None and row.media_path:
                attached.append(descriptor(row[0].media_id, row.media_path, row.media_name, row.media_size))
            attached.extend(descriptor(file.id, file.path, file.original_name, file.size)
                            for file in extras.get(row[0].id, []))
            if attached:
                item["attachments"] = attached
            if item["id"] in mentions_by_message:
                item["mentions"] = mentions_by_message[item["id"]]
            if row[0].thread_root_id is not None:
                item["thread_root_id"] = row[0].thread_root_id
            elif item["id"] in thread_counts:
                item["thread_reply_count"] = thread_counts[item["id"]]
        return messages

    async def _decrypt_history_rows(self, rows, mentions_by_message, *, include_rich: bool) -> tuple[list[dict], list[str]]:
        """Параллельно расшифровывает контент сообщений и превью
        их reply-целей."""
        contents = await asyncio.gather(
            *(render_message_content(row[0], mentions_by_message.get(row[0].id, []),
                                     group_chat=row.chat_type == ChatType.group, include_rich=include_rich) for row in rows)
        )
        positions = [index for index,row in enumerate(rows) if row.reply_id]
        decoded = await asyncio.gather(*(decrypt_preview(rows[index].reply_content) for index in positions))
        replies = [""] * len(rows)
        for index, content in zip(positions, decoded):
            replies[index] = content
        return list(contents), replies

    @staticmethod
    def _assemble_messages(
        rows,
        contents: list[dict],
        reply_contents: list[str],
        reactions_by_msg: dict[int, list[dict]],
        *, include_rich: bool = True,
    ) -> list[dict]:
        """Собирает финальный список сообщений из строк JOIN-запроса
        и заранее расшифрованного контента."""
        messages = []
        for i, row in enumerate(rows):
            msg = row[0]

            reply_to_data = None
            if row.reply_id:
                reply_to_data = {
                    "id": row.reply_id,
                    "sender_id": row.reply_sender_id,
                    "sender_username": row.reply_sender_username,
                    "content": reply_contents[i],
                    **({"content_format": RICH_FORMAT} if include_rich and row.reply_content_format == RICH_FORMAT else {}),
                    "media_url": row.reply_media_path,
                    **attachment_fields(row.reply_media_path, row.reply_media_name, row.reply_media_size),
                }

            messages.append(
                {
                    "id": msg.id,
                    "change_version": row.delivery_version or 0,
                    "sender_id": msg.sender_id,
                    "sender_username": row.sender_username,
                    **({"group_mention": msg.group_mention} if msg.group_mention else {}),
                    **({"sender_is_bot": True} if row.sender_is_bot else {}),
                    **contents[i],
                    "created_at": msg.created_at,
                    "reactions": reactions_by_msg.get(msg.id, []),
                    "reply_to": reply_to_data,
                    "media_url": row.media_path,
                    **attachment_fields(row.media_path, row.media_name, row.media_size),
                }
            )

        return messages
