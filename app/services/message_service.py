import asyncio
import os
from uuid import UUID

from fastapi import HTTPException, status
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.crypto.service import (
    async_decrypt_safe,
    async_encrypt_text,
)
from app.models.chat import Chat, ChatMessage, ChatType, CustomEmoji
from app.models.contact import ContactStatus
from app.models.media_file import MediaFile
from app.models.thread import MessageThread
from app.models.user import User
from app.repositories.chat.chat_repo import ChatRepo
from app.repositories.chat.delivery_repo import DeliveryRepo
from app.repositories.chat.member_repo import MemberRepo
from app.repositories.chat.mention_repo import MentionRepo
from app.repositories.chat.message_repo import MessageRepo
from app.repositories.chat.reaction_repo import ReactionRepo
from app.repositories.contact_repo import ContactRepository
from app.repositories.media_repo import MediaRepository
from app.services import group_reads
from app.services.attachment import attachment_fields
from app.services.file_cleanup import remove_files
from app.ws.notifier import ChatNotifier

PAGE_SIZE = 50
REPLY_PREVIEW_LEN = 120


class MessageService:
    def __init__(self, db: AsyncSession) -> None:
        self.db = db
        self.chats = ChatRepo(db)
        self.delivery = DeliveryRepo(db)
        self.members = MemberRepo(db)
        self.mentions = MentionRepo(db)
        self.messages = MessageRepo(db)
        self.reactions = ReactionRepo(db)
        self.contacts = ContactRepository(db)
        self.media = MediaRepository(db)
        self.notifier = ChatNotifier()

    # ── shared helpers (used by send_message AND get_history) ──────────────

    @staticmethod
    def _other_member_id(members, user_id: int) -> int | None:
        """ID собеседника в direct-чате — первый участник, чей user_id
        отличается от переданного. Для group-чатов смысла не имеет,
        но и не используется там."""
        return next((m.user_id for m in members if m.user_id != user_id), None)

    @staticmethod
    async def _decrypt_preview(content_encrypted: str) -> str:
        """Расшифровывает контент и обрезает до REPLY_PREVIEW_LEN —
        используется и для reply_to в send_message, и для reply-превью
        в истории сообщений."""
        text = await async_decrypt_safe(content_encrypted)
        return text[:REPLY_PREVIEW_LEN]

    # ── send_message: orchestrator ─────────────────────────────────────

    async def send_message(
        self,
        chat_id: int,
        sender_id: int,
        content: str,
        media_id: int | None = None,
        reply_to_id: int | None = None,
        client_id: UUID | None = None,
        thread_root_id: int | None = None,
    ) -> dict:
        chat = await self.chats.lock(chat_id)
        members, member_ids = await self._require_membership(chat_id, sender_id)

        other_id = self._other_member_id(members, sender_id)
        if chat.type == ChatType.direct:
            await self._check_direct_chat_permissions(sender_id, other_id, members)

        content = content or ""
        if client_id is not None:
            previous = await self.delivery.lookup(chat_id, sender_id, client_id)
            if previous:
                return await self._retry_response(
                    chat_id,
                    previous.message_id,
                    content,
                    media_id,
                    reply_to_id,
                    client_id,
                    thread_root_id,
                )

        if thread_root_id is not None:
            await self._ensure_thread(chat_id, thread_root_id)
        orig = await self._validate_reply_target(chat_id, reply_to_id)
        if media_id is not None:
            media = await self.db.scalar(
                select(MediaFile)
                .where(MediaFile.id == media_id, MediaFile.uploader_id == sender_id)
                .with_for_update(read=True)
            )
            if not media:
                raise HTTPException(404, "Media not found")
        mentions = await self.mentions.resolve(chat_id, sender_id, content)
        encrypted = await async_encrypt_text(content)
        msg = await self.messages.create(
            chat_id=chat_id,
            sender_id=sender_id,
            content_encrypted=encrypted,
            media_id=media_id,
            reply_to_id=reply_to_id,
            thread_root_id=thread_root_id,
        )

        if mentions:
            await self.mentions.replace(msg.id, mentions)
        version = await self.delivery.record(chat_id, msg.id, sender_id, client_id)
        thread_update = await self._thread_update(chat_id, thread_root_id)
        sender = await self.db.get(User, sender_id)
        media_map = await self._load_media_map(media_id, orig)
        reply_to_obj = await self._build_reply_payload(orig, media_map)
        file = media_map.get(media_id) if media_id else None
        media_url = file.path if file else None
        attachment = attachment_fields(media_url, file.original_name, file.size) if file else {}

        if chat.type == ChatType.direct and other_id:
            await self.contacts.set_unread(other_id, sender_id, True)
        elif chat.type == ChatType.group:
            await group_reads.start_tracking(chat_id, msg.id)

        await self.db.commit()

        ws_payload = {
            "type": "new_message",
            "change_version": version,
            "id": msg.id,
            "chat_id": chat_id,
            "sender_id": sender_id,
            "sender_username": sender.username if sender else None,
            "content": content,
            "created_at": msg.created_at.isoformat(),
            "media_url": media_url,
            **attachment,
            "reply_to": reply_to_obj,
        }
        if mentions:
            ws_payload["mentions"] = mentions
        if thread_root_id is not None:
            ws_payload["thread_root_id"] = thread_root_id
        await self.notifier.new_message(member_ids, sender_id, ws_payload)
        if thread_update:
            await self.notifier.thread_updated(member_ids, chat_id, *thread_update)

        return {
            "id": msg.id,
            "chat_id": msg.chat_id,
            "client_id": client_id,
            "change_version": version,
            "sender_id": msg.sender_id,
            "content": content,
            "created_at": msg.created_at,
            "reply_to_id": reply_to_id,
            "reply_to": reply_to_obj,
            "reactions": [],
            "media_url": media_url,
            **attachment,
            **({"thread_root_id": thread_root_id} if thread_root_id is not None else {}),
            **({"mentions": mentions} if mentions else {}),
        }

    # ── send_message: steps ─────────────────────────────────────────────

    async def _retry_response(
        self,
        chat_id: int,
        message_id: int,
        content: str,
        media_id: int | None,
        reply_to_id: int | None,
        client_id: UUID,
        thread_root_id: int | None = None,
    ) -> dict:
        rows = await self.messages.get_history_with_details(
            chat_id, None, 1, ids=[message_id]
        )
        if not rows:
            raise HTTPException(410, "Сообщение уже удалено")
        msg = rows[0][0]
        item = (await self._render(rows))[0]
        if (item["content"], msg.media_id, msg.reply_to_id, msg.thread_root_id) != (
            content,
            media_id,
            reply_to_id,
            thread_root_id,
        ):
            raise HTTPException(409, "Эта отправка уже сохранена с другим содержимым")
        return {
            **item,
            "chat_id": chat_id,
            "reply_to_id": reply_to_id,
            "client_id": client_id,
            "deduplicated": True,
        }

    async def _require_membership(
        self, chat_id: int, sender_id: int
    ) -> tuple[list, list[int]]:
        """Возвращает (members, member_ids) или кидает 403, если sender
        не состоит в чате."""
        members = await self.members.get_members(chat_id)
        member_ids = [m.user_id for m in members]

        if sender_id not in member_ids:
            raise HTTPException(
                status_code=status.HTTP_403_FORBIDDEN, detail="Not a member"
            )
        return members, member_ids

    async def _ensure_thread(self, chat_id: int, root_id: int) -> None:
        anchor = await self.db.get(MessageThread, root_id)
        if anchor:
            if anchor.chat_id != chat_id:
                raise HTTPException(404, "Thread not found")
            return
        # First reply creates the anchor while the chat write lock is held.
        root = await self.db.scalar(select(ChatMessage).where(
            ChatMessage.chat_id == chat_id, ChatMessage.id == root_id,
            ChatMessage.is_deleted.is_(False),
        ).with_for_update(read=True))
        if not root:
            raise HTTPException(404, "Thread root not found")
        if root.thread_root_id is not None:
            raise HTTPException(400, "A thread reply cannot be a new thread root")
        self.db.add(MessageThread(root_id=root_id, chat_id=chat_id))
        await self.db.flush()

    async def _thread_update(self, chat_id: int, root_id: int | None):
        if root_id is None:
            return None
        root_version = await self.delivery.record(chat_id, root_id)
        count = (await self.messages.thread_counts(chat_id, [root_id])).get(root_id, 0)
        return root_id, count, root_version

    async def _validate_reply_target(
        self, chat_id: int, reply_to_id: int | None
    ) -> ChatMessage | None:
        """Если reply_to_id указан — проверяет, что сообщение существует
        и принадлежит этому же чату. Возвращает оригинал или None."""
        if not reply_to_id:
            return None

        orig = await self.db.scalar(
            select(ChatMessage)
            .where(ChatMessage.id == reply_to_id)
            .with_for_update(read=True)
        )
        if not orig or orig.is_deleted:
            raise HTTPException(
                status_code=status.HTTP_404_NOT_FOUND,
                detail="Reply message not found",
            )
        if orig.chat_id != chat_id:
            raise HTTPException(
                status_code=status.HTTP_400_BAD_REQUEST,
                detail="Invalid reply target",
            )
        return orig

    async def _check_direct_chat_permissions(
        self, sender_id: int, other_id: int | None, members: list
    ) -> None:
        """Для direct-чата проверяет наличие контакта и отсутствие
        блокировки в обе стороны. Кидает 403/404 при нарушении."""
        if other_id is None:
            raise HTTPException(
                status_code=status.HTTP_404_NOT_FOUND,
                detail="Chat member not found",
            )

        await self.contacts.lock_pair(sender_id, other_id)
        contact = await self.contacts.get(sender_id, other_id)
        if not contact:
            raise HTTPException(
                status_code=status.HTTP_403_FORBIDDEN, detail="Not in contacts"
            )
        if contact.status != ContactStatus.accepted:
            raise HTTPException(
                status_code=status.HTTP_403_FORBIDDEN, detail="Contact is blocked"
            )

        reverse = await self.contacts.get(other_id, sender_id)
        if reverse and reverse.status == ContactStatus.blocked:
            raise HTTPException(
                status_code=status.HTTP_403_FORBIDDEN, detail="You are blocked"
            )

    async def _load_media_map(
        self, media_id: int | None, orig: ChatMessage | None
    ) -> dict[int, MediaFile]:
        """Батчем подгружает пути для media_id текущего сообщения и
        media_id оригинала (если это reply на сообщение с медиа)."""
        media_ids_needed: set[int] = set()
        if media_id:
            media_ids_needed.add(media_id)
        if orig and orig.media_id:
            media_ids_needed.add(orig.media_id)

        if not media_ids_needed:
            return {}

        result = await self.db.execute(
            select(MediaFile).where(MediaFile.id.in_(media_ids_needed))
        )
        return {mf.id: mf for mf in result.scalars().all()}

    async def _build_reply_payload(
        self, orig: ChatMessage | None, media_map: dict[int, MediaFile]
    ) -> dict | None:
        """Собирает превью оригинального сообщения для reply_to в ответе."""
        if not orig:
            return None

        file = media_map.get(orig.media_id) if orig.media_id else None
        return {
            "id": orig.id,
            "sender_id": orig.sender_id,
            "sender_username": (await self.db.get(User, orig.sender_id)).username,
            "content": await self._decrypt_preview(orig.content_encrypted),
            "media_url": file.path if file else None,
            **(attachment_fields(file.path, file.original_name, file.size) if file else {}),
        }

    # ── get_history: orchestrator ───────────────────────────────────────

    async def get_history(
        self, chat_id: int, user_id: int, cursor: int | None, mark_read: bool = True, *, limit: int = PAGE_SIZE, timeline_only: bool = False
    ) -> dict:
        await self._require_history_access(chat_id, user_id)
        # Capture before reading messages. A racing write can only be seen twice.
        position = await self.delivery.latest(chat_id) if cursor is None else None

        rows = await self.messages.get_history_with_details(
            chat_id, cursor, limit + 1, timeline_only=timeline_only
        )
        if not rows:
            return {"messages": [], "next_cursor": None, "sync_cursor": position}

        next_cursor = rows[limit - 1][0].id if len(rows) > limit else None
        rows = rows[:limit]

        messages = await self._render(rows)

        # Legacy clients mark only the page actually returned, never a later send.
        if mark_read and cursor is None:
            await self.mark_read(chat_id, user_id, messages[0]["id"], legacy=True)
        return {
            "messages": messages,
            "next_cursor": next_cursor,
            "sync_cursor": position,
        }

    async def _render(self, rows) -> list[dict]:
        if not rows:
            return []
        reactions = await self._load_reactions_by_message(rows)
        contents, replies = await self._decrypt_history_rows(rows)
        messages = self._assemble_messages(rows, contents, replies, reactions)
        roots = [row[0].id for row in rows if row[0].thread_root_id is None]
        counts = await self.messages.thread_counts(rows[0][0].chat_id, roots)
        mentions_by_message = await self.mentions.for_messages([item["id"] for item in messages])
        for item, row in zip(messages, rows):
            if item["id"] in mentions_by_message:
                item["mentions"] = mentions_by_message[item["id"]]
            if row[0].thread_root_id is not None:
                item["thread_root_id"] = row[0].thread_root_id
            elif item["id"] in counts:
                item["thread_reply_count"] = counts[item["id"]]
        return messages

    async def list_threads(self, chat_id: int, user_id: int, cursor: int | None, limit: int) -> dict:
        await self._require_history_access(chat_id, user_id)
        rows = await self.messages.list_threads(chat_id, cursor, limit + 1)
        page = rows[:limit]
        ids = list({message_id for root_id, _, last_id in page for message_id in (root_id, last_id)})
        messages = await self.messages.get_history_with_details(chat_id, None, len(ids), ids=ids) if ids else []
        rendered = {item["id"]: item for item in await self._render(messages)}
        return {
            "threads": [
                {"root_id": root_id, "root": rendered.get(root_id), "last_reply": rendered[last_id], "reply_count": count}
                for root_id, count, last_id in page if last_id in rendered
            ],
            "next_cursor": page[-1][0] if len(rows) > limit else None,
        }

    async def get_thread(self, chat_id: int, user_id: int, root_id: int, cursor: int | None, limit: int) -> dict:
        await self._require_history_access(chat_id, user_id)
        anchor = await self.db.get(MessageThread, root_id)
        if anchor and anchor.chat_id != chat_id:
            raise HTTPException(404, "Thread not found")
        roots = await self.messages.get_history_with_details(chat_id, None, 1, ids=[root_id], timeline_only=True)
        if not anchor and not roots:
            raise HTTPException(404, "Thread root not found")
        root = (await self._render(roots))[0] if roots else None
        rows = await self.messages.get_history_with_details(chat_id, cursor, limit + 1, thread_root_id=root_id)
        count = (await self.messages.thread_counts(chat_id, [root_id])).get(root_id, 0)
        return {
            "root_id": root_id, "root": root,
            "messages": await self._render(rows[:limit]),
            "next_cursor": rows[limit - 1][0].id if len(rows) > limit else None,
            "reply_count": count,
        }

    async def changes(
        self, chat_id: int, user_id: int, after: int, through: int | None, *, limit: int = PAGE_SIZE
    ) -> dict:
        await self._require_history_access(chat_id, user_id)
        head = await self.delivery.latest(chat_id)
        end = head if through is None else through
        if not after <= end <= head:
            raise HTTPException(409, "Позиция истории устарела")
        page = await self.delivery.page(chat_id, after, end, limit + 1)
        more = len(page) > limit
        page = page[:limit]
        ids = [r.message_id for r in page]
        rows = (
            await self.messages.get_history_with_details(
                chat_id, None, limit, ids=ids
            )
            if ids
            else []
        )
        present = {r[0].id for r in rows}
        return {
            "messages": await self._render(rows),
            "deleted_ids": [mid for mid in ids if mid not in present],
            "sync_cursor": page[-1].version if more else end,
            "through": end,
            "has_more": more,
        }

    # ── get_history: steps ──────────────────────────────────────────────

    async def _require_history_access(self, chat_id: int, user_id: int) -> Chat:
        """Проверяет членство и возвращает чат, либо кидает 403."""
        if not await self.members.get_single_member(chat_id, user_id):
            raise HTTPException(
                status_code=status.HTTP_403_FORBIDDEN, detail="Not a member"
            )
        return await self.chats.get_by_id(chat_id)

    async def mark_read(
        self, chat_id: int, user_id: int, message_id: int, *, legacy: bool = False
    ) -> dict:
        chat = await self.chats.lock(chat_id)
        member = await self.members.get_single_member(chat_id, user_id)
        if not chat or not member:
            raise HTTPException(403, "Not a member")

        visible = select(ChatMessage.id).where(
            ChatMessage.chat_id == chat_id, ChatMessage.is_deleted.is_(False)
        )
        if not legacy and not await self.db.scalar(
            visible.where(ChatMessage.id == message_id)
        ):
            raise HTTPException(404, "Message not found")

        latest = await self.db.scalar(
            visible.where(ChatMessage.sender_id != user_id)
            .order_by(ChatMessage.id.desc())
            .limit(1)
        )
        # The chat lock serializes receipts from different devices with sends.
        previous = member.last_read_message_id or 0
        if chat.type == ChatType.group and member.last_read_message_id is None:
            previous = (await group_reads.positions([chat_id], user_id)).get(chat_id, 0)
        through = max(previous, message_id)
        changed = through != member.last_read_message_id
        member.last_read_message_id = through
        unread = (latest or 0) > through
        peer = None
        if chat.type == ChatType.direct:
            members = await self.members.get_members(chat_id)
            other_id = self._other_member_id(members, user_id)
            if other_id:
                if not unread:
                    await self.contacts.set_unread(user_id, other_id, False)
                if changed and other_id in await self.contacts.mutual_ids(user_id):
                    peer = other_id

        await self.db.commit()
        if changed:
            await self.notifier.chat_read(user_id, chat_id, through)
            if peer:
                await self.notifier.messages_read(peer, chat_id, through)
        return {"has_unread": unread, "read_through": through}

    async def _load_reactions_by_message(self, rows) -> dict[int, list[dict]]:
        """Грузит реакции для всех сообщений страницы + резолвит ссылки
        на кастомные эмодзи в URL."""
        msg_ids = [row[0].id for row in rows]
        all_reactions = await self.reactions.get_by_messages(msg_ids)

        custom_emoji_ids = [
            r.custom_emoji_id for r in all_reactions if r.custom_emoji_id
        ]
        custom_emoji_map: dict[int, str] = {}

        if custom_emoji_ids:
            ce_result = await self.db.execute(
                select(CustomEmoji).where(CustomEmoji.id.in_(custom_emoji_ids))
            )
            for ce in ce_result.scalars().all():
                custom_emoji_map[ce.id] = (
                    f"/media/emojis/{os.path.basename(ce.file_location)}"
                )

        reactions_by_msg: dict[int, list[dict]] = {}
        for r in all_reactions:
            item = {"emoji": r.emoji, "user_id": r.user_id}
            if r.custom_emoji_id and r.custom_emoji_id in custom_emoji_map:
                item["custom_emoji_url"] = custom_emoji_map[r.custom_emoji_id]
            reactions_by_msg.setdefault(r.message_id, []).append(item)

        return reactions_by_msg

    async def _decrypt_history_rows(self, rows) -> tuple[list[str], list[str]]:
        """Параллельно расшифровывает контент сообщений и превью
        их reply-целей."""
        contents = await asyncio.gather(
            *[async_decrypt_safe(row[0].content_encrypted) for row in rows]
        )
        reply_contents = await asyncio.gather(
            *[
                self._decrypt_preview(row.reply_content)
                if row.reply_id
                else asyncio.sleep(0, result="")
                for row in rows
            ]
        )
        return list(contents), list(reply_contents)

    @staticmethod
    def _assemble_messages(
        rows,
        contents: list[str],
        reply_contents: list[str],
        reactions_by_msg: dict[int, list[dict]],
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
                    "media_url": row.reply_media_path,
                    **attachment_fields(row.reply_media_path, row.reply_media_name, row.reply_media_size),
                }

            messages.append(
                {
                    "id": msg.id,
                    "change_version": row.delivery_version or 0,
                    "sender_id": msg.sender_id,
                    "sender_username": row.sender_username,
                    "content": contents[i],
                    "created_at": msg.created_at,
                    "reactions": reactions_by_msg.get(msg.id, []),
                    "reply_to": reply_to_data,
                    "media_url": row.media_path,
                    **attachment_fields(row.media_path, row.media_name, row.media_size),
                }
            )

        return messages

    # ── delete / edit ─────────────────────────────────────────────────────

    async def delete_message(self, chat_id: int, user_id: int, message_id: int) -> None:
        await self.chats.lock(chat_id)
        msg = await self.messages.get_by_id(message_id)
        if not msg or msg.chat_id != chat_id:
            raise HTTPException(
                status_code=status.HTTP_404_NOT_FOUND, detail="Сообщение не найдено"
            )

        await self._require_membership(chat_id, user_id)
        if msg.sender_id != user_id:
            raise HTTPException(
                status_code=status.HTTP_403_FORBIDDEN,
                detail="Нельзя удалить чужое сообщение",
            )

        if msg.is_deleted:
            # Уже удалено — идемпотентно, повторно не уведомляем.
            return

        locked_media = await self.media.lock_files([msg.media_id]) if msg.media_id is not None else []
        await self.messages.soft_delete(msg.id)
        paths = await self.media.remove_unreferenced(locked_media)
        await self.delivery.record(chat_id, msg.id)
        thread_update = await self._thread_update(chat_id, msg.thread_root_id)
        await self.db.commit()
        await remove_files(paths)

        member_ids = await self.members.get_member_ids(msg.chat_id)

        await self.notifier.message_deleted(member_ids, msg.chat_id, message_id)
        if thread_update:
            await self.notifier.thread_updated(member_ids, chat_id, *thread_update)

    async def edit_message(
        self, chat_id: int, user_id: int, message_id: int, new_content: str
    ) -> None:
        await self.chats.lock(chat_id)
        msg = await self.messages.get_by_id(message_id)
        if not msg or msg.chat_id != chat_id:
            raise HTTPException(
                status_code=status.HTTP_404_NOT_FOUND, detail="Сообщение не найдено"
            )

        await self._require_membership(chat_id, user_id)
        if msg.sender_id != user_id:
            raise HTTPException(
                status_code=status.HTTP_403_FORBIDDEN,
                detail="Нельзя редактировать чужое сообщение",
            )

        if msg.is_deleted:
            raise HTTPException(
                status_code=status.HTTP_404_NOT_FOUND,
                detail="Сообщение не найдено",
            )

        previous = (await self.mentions.for_messages([msg.id])).get(msg.id, [])
        mentions = await self.mentions.resolve(chat_id, user_id, new_content, previous)
        changed_mentions = mentions != previous
        if changed_mentions:
            await self.mentions.replace(msg.id, mentions)
        new_mentions = sorted({item["user_id"] for item in mentions} - {item["user_id"] for item in previous})
        encrypted = await async_encrypt_text(new_content)

        await self.messages.update_content(msg.id, encrypted)
        version = await self.delivery.record(chat_id, msg.id)
        await self.db.commit()

        member_ids = await self.members.get_member_ids(msg.chat_id)

        await self.notifier.message_edited(
            member_ids, chat_id, message_id, new_content, version,
            mentions=mentions if changed_mentions else None, new_mentions=new_mentions,
        )
