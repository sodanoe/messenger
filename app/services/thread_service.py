"""Personal thread subscriptions and inbox previews under the conversation ACL."""
import asyncio

from fastapi import HTTPException
from sqlalchemy import and_, func, or_, select
from sqlalchemy.ext.asyncio import AsyncSession
from sqlalchemy.dialects.postgresql import insert
from sqlalchemy.orm import aliased

from app.crypto.service import async_decrypt_safe
from app.models.chat import Chat, ChatMember, ChatMessage
from app.models.thread import MessageThread, ThreadFollow
from app.models.user import User
from app.repositories.chat.chat_repo import ChatRepo
from app.repositories.chat.member_repo import MemberRepo
from app.ws.notifier import ChatNotifier


async def ensure_thread_anchor(db: AsyncSession, chat_id: int, root_id: int) -> None:
    anchor = await db.get(MessageThread, root_id)
    if anchor:
        if anchor.chat_id != chat_id:
            raise HTTPException(404, "Thread not found")
        return
    # First reply or follow creates the anchor under the chat write lock.
    root = await db.scalar(select(ChatMessage).where(
        ChatMessage.chat_id == chat_id, ChatMessage.id == root_id,
        ChatMessage.is_deleted.is_(False),
    ).with_for_update(read=True))
    if not root:
        raise HTTPException(404, "Thread root not found")
    if root.thread_root_id is not None:
        raise HTTPException(400, "A thread reply cannot be a new thread root")
    db.add(MessageThread(root_id=root_id, chat_id=chat_id))
    await db.flush()


async def latest_reply_id(db: AsyncSession, chat_id: int, root_id: int, before_id: int | None = None) -> int | None:
    stmt = select(func.max(ChatMessage.id)).where(
        ChatMessage.chat_id == chat_id, ChatMessage.thread_root_id == root_id, ChatMessage.is_deleted.is_(False),
    )
    if before_id is not None:
        stmt = stmt.where(ChatMessage.id < before_id)
    return await db.scalar(stmt)


async def auto_follow_thread(
    db: AsyncSession, chat_id: int, root_id: int, member_ids: list[int],
    candidates: set[int], *, include_root_author: bool = False, before_id: int | None = None,
) -> list[int]:
    """Only subscribe absent preferences, never override an explicit unfollow.

    Called under the same conversation lock and write transaction as a reply
    or edit; the membership FK also prevents retained access after removal.
    """
    if include_root_author:
        root_author = await db.scalar(select(ChatMessage.sender_id).where(
            ChatMessage.id == root_id, ChatMessage.chat_id == chat_id,
            ChatMessage.is_deleted.is_(False),
        ))
        if root_author is not None:
            candidates = candidates | {root_author}
    targets = sorted(candidates.intersection(member_ids))
    if not targets:
        return []
    baseline = await latest_reply_id(db, chat_id, root_id, before_id)
    query = insert(ThreadFollow).values([
        {"chat_id":chat_id,"root_id":root_id,"user_id":uid,"following":True, "last_read_reply_id":baseline} for uid in targets
    ]).on_conflict_do_nothing(index_elements=[ThreadFollow.user_id, ThreadFollow.root_id])
    return list(await db.scalars(query.returning(ThreadFollow.user_id)))


class ThreadService:
    def __init__(self, db: AsyncSession):
        self.db = db
        self.chats = ChatRepo(db)
        self.members = MemberRepo(db)
        self.notifier = ChatNotifier()

    async def set_follow(self, chat_id: int, root_id: int, user_id: int, following: bool) -> None:
        chat = await self.chats.lock(chat_id)
        if not chat or not await self.members.get_single_member(chat_id, user_id):
            raise HTTPException(404, "Thread not found")
        await ensure_thread_anchor(self.db, chat_id, root_id)
        row = await self.db.get(ThreadFollow, (user_id, root_id))
        if row is not None and row.following == following:
            return
        baseline = await latest_reply_id(self.db, chat_id, root_id) if following else None
        if row is None:
            self.db.add(ThreadFollow(user_id=user_id, root_id=root_id, chat_id=chat_id,
                                     following=following, last_read_reply_id=baseline))
        else:
            row.following = following
            if following:
                row.last_read_reply_id = max(row.last_read_reply_id or 0, baseline or 0) or None
        await self.db.commit()
        await self.notifier.thread_follow_updated([user_id], chat_id, root_id)

    async def mark_read(self, chat_id: int, root_id: int, user_id: int, message_id: int) -> dict:
        chat = await self.chats.lock(chat_id)
        if not chat or not await self.members.get_single_member(chat_id, user_id):
            raise HTTPException(404, "Thread not found")
        if not await self.db.scalar(select(ChatMessage.id).where(
            ChatMessage.chat_id == chat_id, ChatMessage.thread_root_id == root_id,
            ChatMessage.id == message_id, ChatMessage.is_deleted.is_(False),
        )):
            raise HTTPException(404, "Thread reply not found")
        row = await self.db.get(ThreadFollow, (user_id, root_id))
        if row is None:
            return {"following": False, "read_through": None}
        previous = row.last_read_reply_id or 0
        if message_id > previous:
            row.last_read_reply_id = message_id
            await self.db.commit()
            await self.notifier.thread_follow_updated([user_id], chat_id, root_id)
        return {"following": row.following, "read_through": row.last_read_reply_id}

    async def list_followed(self, user_id: int, cursor: int | None, limit: int) -> dict:
        root = aliased(ChatMessage, name="thread_root")
        last = aliased(ChatMessage, name="last_reply")
        replies = (ChatMessage.chat_id == ThreadFollow.chat_id,
                   ChatMessage.thread_root_id == ThreadFollow.root_id,
                   ChatMessage.is_deleted.is_(False))
        last_id = select(func.max(ChatMessage.id)).where(*replies).correlate(ThreadFollow).scalar_subquery()
        count = select(func.count(ChatMessage.id)).where(*replies).correlate(ThreadFollow).scalar_subquery()
        unread = select(func.count(ChatMessage.id)).where(
            *replies, ChatMessage.sender_id != user_id,
            ChatMessage.id > func.coalesce(ThreadFollow.last_read_reply_id, 0),
        ).correlate(ThreadFollow).scalar_subquery()
        activity = func.coalesce(last.id, root.id)
        stmt = (
            select(ThreadFollow.chat_id, ThreadFollow.root_id, Chat.name.label("chat_name"),
                   root.id.label("visible_root"), root.content_encrypted.label("root_content"),
                   root.media_id.label("root_media"), last.content_encrypted.label("reply_content"),
                   last.media_id.label("reply_media"), User.username.label("sender_username"),
                   activity.label("last_message_id"), func.coalesce(last.created_at, root.created_at).label("created_at"),
                   count.label("reply_count"), unread.label("unread_count"),
                   ThreadFollow.last_read_reply_id.label("read_through"))
            .select_from(ThreadFollow)
            .join(ChatMember, and_(ChatMember.chat_id == ThreadFollow.chat_id, ChatMember.user_id == ThreadFollow.user_id))
            .join(Chat, Chat.id == ThreadFollow.chat_id)
            .outerjoin(root, and_(root.id == ThreadFollow.root_id, root.chat_id == ThreadFollow.chat_id, root.is_deleted.is_(False)))
            .outerjoin(last, and_(last.id == last_id, last.chat_id == ThreadFollow.chat_id))
            .outerjoin(User, User.id == func.coalesce(last.sender_id, root.sender_id))
            .where(ThreadFollow.user_id == user_id, ThreadFollow.following.is_(True),
                   or_(root.id.is_not(None), last.id.is_not(None)))
        )
        if cursor is not None:
            stmt = stmt.where(activity < cursor)
        rows = (await self.db.execute(stmt.order_by(activity.desc()).limit(limit + 1))).all()
        page = rows[:limit]

        async def render(row):
            root_preview, reply_preview = await asyncio.gather(
                async_decrypt_safe(row.root_content), async_decrypt_safe(row.reply_content),
            )
            return {
                "chat_id": row.chat_id, "root_id": row.root_id, "chat_name": row.chat_name,
                "root_preview": (root_preview or "")[:240] if row.visible_root is not None else None,
                "root_has_media": row.root_media is not None,
                "last_preview": (reply_preview or "")[:240] if row.reply_count else (root_preview[:240] if root_preview else ""),
                "last_has_media": row.reply_media is not None if row.reply_count else row.root_media is not None,
                "sender_username": row.sender_username, "last_message_id": row.last_message_id,
                "created_at": row.created_at, "reply_count": row.reply_count,
                "unread_count": row.unread_count, "read_through": row.read_through,
            }

        rendered = await asyncio.gather(*(render(row) for row in page))
        # Decryption happens outside SQL. Do not send previews if access or
        # the follow was revoked while a page was being rendered.
        visible = set(await self.db.scalars(
            select(ThreadFollow.root_id)
            .join(ChatMember, and_(ChatMember.chat_id == ThreadFollow.chat_id, ChatMember.user_id == ThreadFollow.user_id))
            .where(ThreadFollow.user_id == user_id, ThreadFollow.following.is_(True),
                   ThreadFollow.root_id.in_([row.root_id for row in page]))
        )) if page else set()
        return {
            "threads": [item for item in rendered if item["root_id"] in visible],
            "next_cursor": page[-1].last_message_id if len(rows) > limit else None,
        }
