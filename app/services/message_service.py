from pathlib import Path
from uuid import UUID

from fastapi import HTTPException, status
from redis.exceptions import RedisError
from sqlalchemy import func, select
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.rate_limit import rate_limit
from app.core.media_types import IMAGE_EXTENSIONS
from app.core.redis_client import get_redis
from app.crypto.service import async_decrypt_text, async_encrypt_text
from app.crypto.rich import RichIntegrityError
from app.schemas.rich import MARKDOWN_FORMAT, RICH_FORMAT, RichDocument, plain_projection, canonical_rich_bytes
from app.services.rich_content import scan_rich_mentions, rich_trigger_token
from app.services.rich_message import read_rich_message, rich_fields, write_rich_message
from app.services.rich_budget import MAX_FULL_RICH_DOCUMENTS, rich_prefix
from app.services.chat_policy import require_active_chat, require_channel_post
from app.models.chat import ChatMember, ChatMessage, ChatRole, ChatType
from app.models.media_file import MediaFile
from app.models.thread import MessageThread, ThreadFollow
from app.models.user import User
from app.repositories.chat.chat_repo import ChatRepo
from app.repositories.chat.delivery_repo import DeliveryRepo
from app.repositories.chat.member_repo import MemberRepo
from app.repositories.chat.mention_repo import MAX_RESOLVED_MENTIONS, MentionRepo, parse_mentions
from app.repositories.chat.message_repo import MessageRepo
from app.repositories.contact_repo import ContactRepository
from app.repositories.media_repo import MediaRepository
from app.repositories.message_attachment_repo import MessageAttachmentRepo, descriptor
from app.repositories.user_repo import UserRepository
from app.services import group_reads
from app.services.attachment import attachment_fields
from app.services.contact_service import ContactService
from app.services.file_cleanup import remove_files
from app.services.message_renderer import MessageRenderer, decrypt_preview
from app.services.outgoing_webhook_service import enqueue_outgoing
from app.services.push_queue import enqueue_push_if_enabled
from app.services.presence import online_ids
from app.services.thread_service import auto_follow_thread, ensure_thread_anchor
from app.ws.notifier import ChatNotifier

PAGE_SIZE = 50


class MessageService:
    def __init__(self, db: AsyncSession) -> None:
        self.db = db
        self.chats = ChatRepo(db)
        self.delivery = DeliveryRepo(db)
        self.members = MemberRepo(db)
        self.mentions = MentionRepo(db)
        self.messages = MessageRepo(db)
        self.renderer = MessageRenderer(db)
        self.contacts = ContactRepository(db)
        self.contact_service = ContactService(db)
        self.media = MediaRepository(db)
        self.attachments = MessageAttachmentRepo(db)
        self.notifier = ChatNotifier()

    # ── shared helpers (used by send_message AND get_history) ──────────────

    @staticmethod
    def _other_member_id(members, user_id: int) -> int | None:
        """ID собеседника в direct-чате — первый участник, чей user_id
        отличается от переданного. Для group-чатов смысла не имеет,
        но и не используется там."""
        return next((m.user_id for m in members if m.user_id != user_id), None)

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
        *, establish_direct: bool = False, rich: RichDocument | None = None,
        media_ids: list[int] | None = None,
    ) -> dict:
        ordered_media_ids = self._normalize_media_ids(media_id, media_ids)
        media_id = ordered_media_ids[0] if ordered_media_ids else None
        chat = await self.chats.lock(chat_id)
        members, member_ids = await self._require_membership(chat_id, sender_id)

        other_id = self._other_member_id(members, sender_id)
        established = False
        if chat.type == ChatType.direct:
            established = await self.contact_service.authorize_direct_send(sender_id, other_id, establish=establish_direct)
        elif sender_id not in await UserRepository(self.db).active_ids([sender_id],lock=True):
            raise HTTPException(403,"Account is inactive")

        content = plain_projection(rich) if rich is not None else (content or "")
        if client_id is not None:
            previous = await self.delivery.lookup(chat_id, sender_id, client_id)
            if previous:
                # A replay does not commit anything. Release the conversation
                # lock before returning, including conflicts and deleted
                # messages, rather than relying on request-scope cleanup.
                try:
                    return await self._retry_response(
                        chat_id,
                        previous.message_id,
                        content,
                        media_id,
                        reply_to_id,
                        client_id,
                        thread_root_id,
                        rich=rich, media_ids=ordered_media_ids,
                    )
                finally:
                    await self.db.rollback()

        require_active_chat(chat)
        await require_channel_post(self.db, chat, sender_id, thread_root_id, members)
        if thread_root_id is not None:
            await ensure_thread_anchor(self.db, chat_id, thread_root_id)
        orig = await self._validate_reply_target(chat_id, reply_to_id)
        files = await self._owned_media(sender_id, ordered_media_ids, images_only=media_ids is not None)
        self._require_rich_attachments(rich, files)
        # A marker of a conversation whose entire history was deleted should
        # not reappear when a completely new conversation starts.
        stale_markers = [member for member in members if member.manual_unread_token]
        cleared_markers = []
        if stale_markers and not await self.db.scalar(select(ChatMessage.id).where(
            ChatMessage.chat_id == chat_id, ChatMessage.is_deleted.is_(False),
        ).limit(1)):
            for member in stale_markers:
                member.manual_unread_token = None
                cleared_markers.append(member.user_id)
        names, groups = self._mention_names(content, rich, group_chat=chat.type == ChatType.group)
        if len(groups) > 1:
            raise HTTPException(400, "Choose either @channel or @here")
        group = next(iter(groups), None)
        recipients = await self._group_recipients(chat_id, sender_id, members, group) if group else {}
        mentions = await self.mentions.resolve(chat_id, sender_id, names)
        encrypted = await async_encrypt_text(content)
        msg = await self.messages.create(
            chat_id=chat_id,
            sender_id=sender_id,
            content_encrypted=encrypted,
            media_id=media_id,
            reply_to_id=reply_to_id,
            thread_root_id=thread_root_id,
            group_mention=group,
        )

        if len(ordered_media_ids) > 1:
            self.attachments.add(msg.id, ordered_media_ids)
            await self.db.flush()
        extra_content = {}
        if rich is not None:
            revision = await write_rich_message(msg, encrypted, rich)
            extra_content = rich_fields(rich, revision, mentions, group, group_chat=chat.type == ChatType.group)
            await self.db.flush()

        if recipients:
            self.mentions.save_group(msg.id, recipients)
        if mentions:
            await self.mentions.replace(msg.id, mentions)
        auto_followed = []
        if thread_root_id is not None:
            auto_followed = await auto_follow_thread(
                self.db, chat_id, thread_root_id, member_ids,
                {sender_id, *recipients, *(item["user_id"] for item in mentions)}, include_root_author=True, before_id=msg.id,
            )
        version = await self.delivery.record(chat_id, msg.id, sender_id, client_id)
        thread_update = await self._thread_update(chat_id, thread_root_id)
        sender = await self.db.get(User, sender_id)
        media_map = await self._load_media_map(media_id, orig)
        reply_to_obj = await self._build_reply_payload(orig, media_map)
        file = media_map.get(media_id) if media_id else None
        media_url = file.path if file else None
        attachment = attachment_fields(media_url, file.original_name, file.size) if file else {}
        if ordered_media_ids:
            attachment["attachments"] = [descriptor(mid, files[mid].path, files[mid].original_name, files[mid].size)
                                         for mid in ordered_media_ids]

        if chat.type == ChatType.direct and other_id:
            for member in members:
                if member.hidden:
                    member.hidden = False
            if thread_root_id is not None:
                recipient = next(member for member in members if member.user_id == other_id)
                if recipient.last_read_message_id is None:
                    contact = await self.contacts.get(other_id, sender_id)
                    if contact and not contact.has_unread:
                        recipient.last_read_message_id = await self.db.scalar(
                            select(func.max(ChatMessage.id)).where(
                                ChatMessage.chat_id == chat_id, ChatMessage.id < msg.id,
                                ChatMessage.is_deleted.is_(False),
                            )
                        ) or 0
            await self.contacts.set_unread(other_id, sender_id, True)
        elif chat.type == ChatType.group:
            await group_reads.start_tracking(chat_id, msg.id)
            if sender and not sender.is_bot:
                if rich is None:
                    await enqueue_outgoing(self.db, chat_id, msg.id, content)
                else:
                    await enqueue_outgoing(self.db, chat_id, msg.id, content, trigger=rich_trigger_token(rich))

        await enqueue_push_if_enabled(self.db, msg.id)
        await self.db.commit()
        if established and other_id is not None:
            await self.contact_service.refresh_pair(sender_id, other_id)

        ws_payload = {
            "type": "new_message",
            "change_version": version,
            "id": msg.id,
            "chat_id": chat_id,
            "sender_id": sender_id,
            "sender_username": sender.username if sender else None,
            **({"sender_is_bot": True} if sender and sender.is_bot else {}),
            "content": content,
            **extra_content,
            "created_at": msg.created_at.isoformat(),
            "media_url": media_url,
            **attachment,
            "reply_to": reply_to_obj,
        }
        if mentions:
            ws_payload["mentions"] = mentions
        if group:
            ws_payload["group_mention"] = group
        if thread_root_id is not None:
            ws_payload["thread_root_id"] = thread_root_id
        await self.notifier.new_message(member_ids, sender_id, ws_payload, group_targets=set(recipients))
        if cleared_markers:
            await self.notifier.chat_updated(cleared_markers, chat_id)
        if thread_update:
            await self.notifier.thread_updated(member_ids, chat_id, *thread_update)
        if auto_followed:
            await self.notifier.thread_follow_updated(auto_followed, chat_id, thread_root_id)

        return {
            "id": msg.id,
            "chat_id": msg.chat_id,
            "client_id": client_id,
            "change_version": version,
            "sender_id": msg.sender_id,
            **({"sender_is_bot": True} if sender and sender.is_bot else {}),
            "content": content,
            **extra_content,
            "created_at": msg.created_at,
            "reply_to_id": reply_to_id,
            "reply_to": reply_to_obj,
            "reactions": [],
            "media_url": media_url,
            **attachment,
            **({"thread_root_id": thread_root_id} if thread_root_id is not None else {}),
            **({"mentions": mentions} if mentions else {}),
            **({"group_mention": group} if group else {}),
        }

    # ── send_message: steps ─────────────────────────────────────────────

    @staticmethod
    def _normalize_media_ids(media_id: int | None, media_ids: list[int] | None) -> list[int]:
        if media_ids is None:
            return [media_id] if media_id is not None else []
        if (media_id is not None or not 1 <= len(media_ids) <= 10
                or len(set(media_ids)) != len(media_ids)
                or any(type(mid) is not int or mid <= 0 for mid in media_ids)):
            raise HTTPException(422, "Provide one to ten distinct media IDs, without media_id")
        return list(media_ids)

    async def _owned_media(self, sender_id: int, ids: list[int], *, images_only: bool):
        if not ids:
            return {}
        rows = await self.db.scalars(
            select(MediaFile).where(MediaFile.id.in_(ids), MediaFile.uploader_id == sender_id)
            .order_by(MediaFile.id).with_for_update(read=True)
        )
        files = {file.id: file for file in rows}
        if len(files) != len(ids):
            raise HTTPException(404, "Media not found")
        if images_only and any(Path(file.path).suffix.lower() not in IMAGE_EXTENSIONS for file in files.values()):
            raise HTTPException(422, "Album accepts images only")
        return files

    @staticmethod
    def _require_rich_attachments(rich: RichDocument | None, files):
        if rich is None:
            return
        image_ids = (block.attachment_id for block in rich.blocks if block.type == "image")
        if any(mid not in files or Path(files[mid].path).suffix.lower() not in IMAGE_EXTENSIONS
               for mid in image_ids):
            raise HTTPException(422, "Inline images must reference attached images")

    @staticmethod
    def _mention_names(content: str, rich: RichDocument | None, *, group_chat: bool) -> tuple[set[str], set[str]]:
        if rich is None:
            return parse_mentions(content, group_chat=group_chat)
        scan = scan_rich_mentions(rich, group_chat=group_chat)
        return set(scan.personal), set(scan.groups)

    async def _group_recipients(
        self, chat_id: int, sender_id: int, members: list[ChatMember], group: str,
    ) -> dict[int, int]:
        """Called under the chat lock, after replay detection and send authorization."""
        sender = await self.db.get(User, sender_id)
        if not sender or sender.is_bot or not any(
            member.user_id == sender_id and member.role == ChatRole.admin for member in members
        ):
            raise HTTPException(403, "Only chat admins can use @channel or @here")
        if len(members) - 1 > MAX_RESOLVED_MENTIONS:
            raise HTTPException(400, f"Group mentions require at most {MAX_RESOLVED_MENTIONS} other members")
        redis = get_redis()
        try:
            await rate_limit(redis, f"mention:sender:{sender_id}", 3, detail="Group mention sender limit exceeded")
            await rate_limit(redis, f"mention:chat:{chat_id}", 1, detail="Group mention chat limit exceeded")
            recipients = await self.mentions.eligible_members(chat_id, sender_id)
            if group == "here":
                online = await online_ids(redis, list(recipients))
                recipients = {uid: member_id for uid, member_id in recipients.items() if uid in online}
            return recipients
        except RedisError as exc:
            raise HTTPException(503, "Group mentions temporarily unavailable") from exc

    async def _retry_response(
        self,
        chat_id: int,
        message_id: int,
        content: str,
        media_id: int | None,
        reply_to_id: int | None,
        client_id: UUID,
        thread_root_id: int | None = None,
        *, rich: RichDocument | None = None, media_ids: list[int] | None = None,
    ) -> dict:
        rows = await self.messages.get_history_with_details(
            chat_id, None, 1, ids=[message_id]
        )
        if not rows:
            raise HTTPException(410, "Сообщение уже удалено")
        msg = rows[0][0]
        item = (await self.renderer.render(rows))[0]
        expected_format = RICH_FORMAT if rich is not None else MARKDOWN_FORMAT
        if msg.content_format != expected_format or (rich is not None and (
            "rich_content" not in item or canonical_rich_bytes(RichDocument.model_validate(item["rich_content"])) != canonical_rich_bytes(rich)
        )):
            raise HTTPException(409, "Эта отправка уже сохранена с другим содержимым")
        if (item["content"], [attachment["id"] for attachment in item.get("attachments", [])], msg.reply_to_id, msg.thread_root_id) != (
            content,
            media_ids if media_ids is not None else ([media_id] if media_id is not None else []),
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
            "content": await decrypt_preview(orig.content_encrypted),
            **({"content_format": RICH_FORMAT} if orig.content_format == RICH_FORMAT else {}),
            "media_url": file.path if file else None,
            **(attachment_fields(file.path, file.original_name, file.size) if file else {}),
        }

    # ── get_history: orchestrator ───────────────────────────────────────

    async def locate_message(self, chat_id: int, user_id: int, message_id: int) -> dict:
        row = await self.messages.locate_visible(chat_id, message_id, user_id)
        if row is None:
            # Same response for nonexistent/deleted, cross-chat or unauthorized content.
            raise HTTPException(404, "Message not found")
        return {"chat_id": chat_id, "message_id": row.id, "thread_root_id": row.thread_root_id}

    async def get_history(
        self, chat_id: int, user_id: int, cursor: int | None, mark_read: bool = True, *, limit: int = PAGE_SIZE, timeline_only: bool = False, include_rich: bool = True
    ) -> dict:
        await self._require_history_access(chat_id, user_id)
        # Capture before reading messages. A racing write can only be seen twice.
        position = await self.delivery.latest(chat_id) if cursor is None else None

        rows = await self.messages.get_history_with_details(
            chat_id, cursor, limit + 1, timeline_only=timeline_only, viewer_id=user_id,
            include_rich=include_rich, rich_limit=MAX_FULL_RICH_DOCUMENTS if include_rich else None,
        )
        if not rows:
            await self._require_history_access(chat_id, user_id)
            return {"messages": [], "next_cursor": None, "sync_cursor": position}

        # candidate_total includes any budget-excluded tail in the same SQL
        # snapshot. A short page does not mean end of the conversation.
        more = len(rows) > limit or (include_rich and rows[0].candidate_total > len(rows))
        rows = rows[:limit]
        next_cursor = rows[-1][0].id if more else None

        messages = await self.renderer.render(rows, include_rich=include_rich)

        # Legacy clients mark only the page actually returned, never a later send.
        if mark_read and cursor is None:
            await self.mark_read(chat_id, user_id, messages[0]["id"], legacy=True)
        await self._require_history_access(chat_id, user_id)
        return {
            "messages": messages,
            "next_cursor": next_cursor,
            "sync_cursor": position,
        }

    async def list_threads(self, chat_id: int, user_id: int, cursor: int | None, limit: int) -> dict:
        await self._require_history_access(chat_id, user_id)
        rows = await self.messages.list_threads(chat_id, user_id, cursor, limit + 1)
        page = rows[:limit]
        candidates = list({message_id for root_id, _, last_id in page for message_id in (root_id, last_id)})
        rich_ids = await self.messages.rich_ids(chat_id, user_id, candidates)
        if rich_ids is None:
            raise HTTPException(403, "Not a member")
        page = rich_prefix(page, rich_ids, lambda row: (row[0], row[2]))
        ids = list({message_id for root_id, _, last_id in page for message_id in (root_id, last_id)})
        messages = await self.messages.get_history_with_details(chat_id, None, len(ids), ids=ids, viewer_id=user_id) if ids else []
        counts = {root_id: count for root_id, count, _ in page}
        rendered = {item["id"]: item for item in await self.renderer.render(messages, thread_counts=counts)}
        followed = set(await self.db.scalars(select(ThreadFollow.root_id).where(
            ThreadFollow.user_id == user_id, ThreadFollow.chat_id == chat_id,
            ThreadFollow.following.is_(True), ThreadFollow.root_id.in_([row[0] for row in page]),
        ))) if page else set()
        await self._require_history_access(chat_id, user_id)
        return {
            "threads": [
                {"root_id": root_id, "root": rendered.get(root_id), "last_reply": rendered[last_id], "reply_count": count, "following": root_id in followed}
                for root_id, count, last_id in page if last_id in rendered
            ],
            "next_cursor": page[-1][0] if len(rows) > len(page) else None,
        }

    async def get_thread(self, chat_id: int, user_id: int, root_id: int, cursor: int | None, limit: int) -> dict:
        await self._require_history_access(chat_id, user_id)
        anchor = await self.db.get(MessageThread, root_id)
        if anchor and anchor.chat_id != chat_id:
            raise HTTPException(404, "Thread not found")
        roots = await self.messages.get_history_with_details(chat_id, None, 1, ids=[root_id], timeline_only=True, viewer_id=user_id)
        if not anchor and not roots:
            raise HTTPException(404, "Thread root not found")
        reserved = int(bool(roots and roots[0][0].content_format == RICH_FORMAT))
        rows = await self.messages.get_history_with_details(chat_id, cursor, limit + 1, thread_root_id=root_id,
                                                            viewer_id=user_id, rich_limit=MAX_FULL_RICH_DOCUMENTS - reserved)
        more = bool(rows and (len(rows) > limit or rows[0].candidate_total > len(rows)))
        counts = await self.messages.thread_counts(chat_id, [root_id])
        root = (await self.renderer.render(roots, thread_counts=counts))[0] if roots else None
        following = await self.db.get(ThreadFollow, (user_id, root_id))
        messages = await self.renderer.render(rows[:limit])
        await self._require_history_access(chat_id, user_id)
        return {
            "root_id": root_id, "root": root,
            "messages": messages,
            "next_cursor": rows[:limit][-1][0].id if more else None,
            "reply_count": counts.get(root_id, 0),
            "following": bool(following and following.chat_id == chat_id and following.following),
            "read_through": following.last_read_reply_id if following else None,
            "read_tracked": following is not None,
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
        rich_ids = await self.messages.rich_ids(chat_id, user_id, [r.message_id for r in page])
        if rich_ids is None:
            raise HTTPException(403, "Not a member")
        admitted = rich_prefix(page, rich_ids, lambda row: (row.message_id,))
        more = more or len(admitted) < len(page)
        page = admitted
        ids = [r.message_id for r in page]
        rows = (
            await self.messages.get_history_with_details(
                chat_id, None, limit, ids=ids, viewer_id=user_id
            )
            if ids
            else []
        )
        present = {r[0].id for r in rows}
        messages = await self.renderer.render(rows)
        await self._require_history_access(chat_id, user_id)
        return {
            "messages": messages,
            "deleted_ids": [mid for mid in ids if mid not in present],
            "sync_cursor": page[-1].version if more else end,
            "through": end,
            "has_more": more,
        }

    # ── get_history: steps ──────────────────────────────────────────────

    async def _require_history_access(self, chat_id: int, user_id: int) -> None:
        """Повторно проверяет актуальное членство, включая после чтения/рендеринга."""
        if not await self.members.get_single_member(chat_id, user_id):
            raise HTTPException(
                status_code=status.HTTP_403_FORBIDDEN, detail="Not a member"
            )

    async def mark_read(
        self, chat_id: int, user_id: int, message_id: int, *, legacy: bool = False,
        manual_unread_token: UUID | None = None, clear_legacy_marker: bool = False,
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
        marker_cleared = bool(member.manual_unread_token and (
            legacy or clear_legacy_marker or member.manual_unread_token == manual_unread_token
        ))
        if marker_cleared:
            member.manual_unread_token = None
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
        if marker_cleared:
            await self.notifier.chat_updated([user_id], chat_id)
        return {
            "has_unread": unread or bool(member.manual_unread_token),
            "read_through": through,
            "manual_unread_token": member.manual_unread_token,
        }

    # ── delete / edit ─────────────────────────────────────────────────────

    async def delete_message(self, chat_id: int, user_id: int, message_id: int) -> None:
        chat = await self.chats.lock(chat_id)
        msg = await self.messages.get_by_id(message_id)
        if not msg or msg.chat_id != chat_id:
            raise HTTPException(
                status_code=status.HTTP_404_NOT_FOUND, detail="Сообщение не найдено"
            )

        await self._require_membership(chat_id, user_id)
        require_active_chat(chat)
        if msg.sender_id != user_id:
            raise HTTPException(
                status_code=status.HTTP_403_FORBIDDEN,
                detail="Нельзя удалить чужое сообщение",
            )

        if msg.is_deleted:
            # Уже удалено — идемпотентно, повторно не уведомляем.
            return

        locked_media = await self.media.lock_files(await self.attachments.ids(msg))
        await self.messages.soft_delete(msg.id)
        if msg.group_mention:
            await self.mentions.clear_group(msg.id)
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
        self, chat_id: int, user_id: int, message_id: int, new_content: str, expected_content: str | None = None,
        *, rich: RichDocument | None = None, expected_content_revision: str | None = None,
    ) -> dict | None:
        chat = await self.chats.lock(chat_id)
        msg = await self.messages.get_by_id(message_id, include_rich=True)
        if not msg or msg.chat_id != chat_id:
            raise HTTPException(
                status_code=status.HTTP_404_NOT_FOUND, detail="Сообщение не найдено"
            )

        _, member_ids_before = await self._require_membership(chat_id, user_id)
        require_active_chat(chat)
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

        expected_format = RICH_FORMAT if rich is not None else MARKDOWN_FORMAT
        if msg.content_format != expected_format:
            raise HTTPException(409, "Message content format differs. Update the client or reopen the message.")
        old_rich = None
        if rich is not None:
            try:
                decoded = await read_rich_message(msg)
            except RichIntegrityError:
                raise HTTPException(409, "Rich message unavailable") from None
            if decoded.revision != expected_content_revision:
                raise HTTPException(409, "Сообщение уже изменилось. Отмените и откройте его заново.")
            old_rich, old_content = decoded.document, decoded.projection
            new_content = plain_projection(rich)
            files = await self._owned_media(user_id, await self.attachments.ids(msg), images_only=False)
            self._require_rich_attachments(rich, files)
        else:
            old_content = await async_decrypt_text(msg.content_encrypted)
        if expected_content is not None and old_content != expected_content:
            raise HTTPException(409, "Сообщение уже изменилось. Отмените и откройте его заново.")
        previous = (await self.mentions.for_messages([msg.id])).get(msg.id, [])
        group_chat = chat.type == ChatType.group
        names, groups = self._mention_names(new_content, rich, group_chat=group_chat)
        old_names, old_groups = set(), set()
        if names or groups:
            old_names, old_groups = self._mention_names(old_content, old_rich, group_chat=group_chat)
        if groups - old_groups:
            raise HTTPException(400, "Group mentions can only be added to new messages")
        legacy_groups = old_groups - {msg.group_mention}
        removed_group = bool(msg.group_mention and msg.group_mention not in groups)
        if removed_group:
            await self.mentions.clear_group(msg.id)
            msg.group_mention = None
        historical = groups & legacy_groups
        mentions = await self.mentions.resolve(chat_id, user_id, names | historical, previous, old_names | legacy_groups)
        changed_mentions = mentions != previous
        if changed_mentions:
            await self.mentions.replace(msg.id, mentions)
        new_mentions = sorted({item["user_id"] for item in mentions} - {item["user_id"] for item in previous})
        auto_followed = []
        if msg.thread_root_id is not None and new_mentions:
            auto_followed = await auto_follow_thread(
                self.db, chat_id, msg.thread_root_id, member_ids_before, set(new_mentions),
            )
        encrypted = await async_encrypt_text(new_content)

        extra_content = {}
        if rich is None:
            await self.messages.update_content(msg.id, encrypted)
        else:
            revision = await write_rich_message(msg, encrypted, rich)
            extra_content = rich_fields(rich, revision, mentions, msg.group_mention, group_chat=group_chat)
            await self.db.flush()
        version = await self.delivery.record(chat_id, msg.id)
        await self.db.commit()

        member_ids = await self.members.get_member_ids(msg.chat_id)

        await self.notifier.message_edited(
            member_ids, chat_id, message_id, new_content, version,
            mentions=mentions if changed_mentions or removed_group else None, new_mentions=new_mentions,
            removed_group=removed_group,
            **({"rich_content_fields": extra_content} if rich is not None else {}),
        )
        if auto_followed:
            await self.notifier.thread_follow_updated(auto_followed, chat_id, msg.thread_root_id)
        if rich is not None:
            return {"content": new_content, "change_version": version, **extra_content,
                    "mentions": mentions, "group_mention": msg.group_mention}
        return None
