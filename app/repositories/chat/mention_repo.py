"""Resolve mentions only against current chat membership, never global users."""

import re

from fastapi import HTTPException
from sqlalchemy import and_, delete, func, select
from sqlalchemy.ext.asyncio import AsyncSession

from app.models import Chat, ChatMember, ChatMessage, MessageMention, User
from app.models.thread import ThreadFollow

# Simple @username supports Unicode word characters, dots and hyphens;
# @{Name with spaces} handles existing non-simple usernames. Avoid emails,
# URLs and code snippets so e.g. @decorator does not ping an unsuspecting user.
# Match rendered code/link contexts before checking mention tokens. In
# particular a link label, destination, unsupported image, or literal HTML
# tag must not produce an unexpected ping.
IGNORED = re.compile(
    r"```[\s\S]*?(?:```|\Z)|`[^`\n]*(?:`|(?=\n|\Z))"
    r"|!?\[[^\[\]\r\n]*\]\([^()\r\n]*(?:\([^()\r\n]*\)[^()\r\n]*)*\)"
    r'|<[a-z][\w-]*\s[^<>\r\n]*>|(?:https?://|www\.|mailto:)[^\s<>"`]+',
    re.IGNORECASE,
)
MENTION = re.compile(r"(?<![\w.+\-/@])@(?:\{([^{}\r\n]{1,64})\}|([\w](?:[\w.-]{0,62}[\w])?))(?![\w-]|\.[\w])")
MAX_RESOLVED_MENTIONS = 100


def mention_names(content: str) -> set[str]:
    cleaned = IGNORED.sub(" ", content or "")
    return {match.group(1) or match.group(2) for match in MENTION.finditer(cleaned)}


def mention_token(username: str) -> str | None:
    if re.fullmatch(r"[\w](?:[\w.-]{0,62}[\w])?", username):
        return "@" + username
    if username and not any(character in username for character in "{}\r\n"):
        return "@{" + username + "}"
    return None


class MentionRepo:
    def __init__(self, db: AsyncSession):
        self.db = db

    async def resolve(self, chat_id: int, sender_id: int, content: str, previous: list[dict] | None = None):
        names = mention_names(content)
        if not names:
            return []
        # If a mention's written token survived an edit, keep its original user
        # identity even if that user renamed themselves and the old name was reused.
        # Retaining an already stored historical mention does not send a new
        # notification or expose a chat to a former member. Inbox and WS ACLs
        # still check current membership. Do not silently retarget reused names.
        retained = {
            item["user_id"]: item for item in previous or [] if item["username"] in names
        }
        remaining = names - {item["username"] for item in retained.values()}
        if remaining:
            rows = (await self.db.execute(
                select(User.id, User.username).join(ChatMember, ChatMember.user_id == User.id)
                .where(ChatMember.chat_id == chat_id, User.username.in_(remaining), User.id != sender_id, User.is_active.is_(True))
                .limit(MAX_RESOLVED_MENTIONS + 1)
            )).all()
            for uid, username in rows:
                retained.setdefault(uid, {"user_id": uid, "username": username})
        if len(retained) > MAX_RESOLVED_MENTIONS:
            raise HTTPException(400, "Too many mentions in one message")
        return sorted(retained.values(), key=lambda item: item["user_id"])

    async def replace(self, message_id: int, mentions: list[dict]) -> None:
        await self.db.execute(delete(MessageMention).where(MessageMention.message_id == message_id))
        self.db.add_all([MessageMention(message_id=message_id, **item) for item in mentions])

    async def for_messages(self, ids: list[int]) -> dict[int, list[dict]]:
        if not ids:
            return {}
        rows = (await self.db.execute(
            select(MessageMention.message_id, MessageMention.user_id, MessageMention.username)
            .where(MessageMention.message_id.in_(ids))
            .order_by(MessageMention.message_id, MessageMention.user_id)
        )).all()
        by_message: dict[int, list[dict]] = {}
        for mid, uid, username in rows:
            by_message.setdefault(mid, []).append({"user_id": uid, "username": username})
        return by_message

    async def suggestions(self, chat_id: int, requester_id: int, q: str, limit: int):
        query = select(User.id, User.username).join(ChatMember, ChatMember.user_id == User.id).where(
            ChatMember.chat_id == chat_id, User.id != requester_id, User.is_active.is_(True),
        )
        if q:
            query = query.where(func.lower(User.username).contains(q.lower(), autoescape=True))
        result = await self.db.execute(query.order_by(func.lower(User.username), User.id).limit(limit * 2))
        items = []
        for uid, username in result:
            token = mention_token(username)
            if token:
                items.append({"user_id": uid, "username": username, "token": token})
        return items[:limit]

    async def inbox(self, user_id: int, cursor: int | None, limit: int):
        # Mention rows can survive leaving a chat; join current membership on
        # every query so a former member cannot read private message previews.
        query = (
            select(ChatMessage, Chat.name, Chat.type, User.username, ChatMember.last_read_message_id, ThreadFollow.last_read_reply_id)
            .join(MessageMention, MessageMention.message_id == ChatMessage.id)
            .join(Chat, Chat.id == ChatMessage.chat_id)
            .join(ChatMember, and_(ChatMember.chat_id == ChatMessage.chat_id, ChatMember.user_id == user_id))
            .join(User, User.id == ChatMessage.sender_id)
            .outerjoin(ThreadFollow, and_(ThreadFollow.user_id == user_id, ThreadFollow.chat_id == ChatMessage.chat_id,
                                           ThreadFollow.root_id == ChatMessage.thread_root_id))
            .where(MessageMention.user_id == user_id, ChatMessage.is_deleted.is_(False))
        )
        if cursor is not None:
            query = query.where(ChatMessage.id < cursor)
        return (await self.db.execute(query.order_by(ChatMessage.id.desc()).limit(limit))).all()
