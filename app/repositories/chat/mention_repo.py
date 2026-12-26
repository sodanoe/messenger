"""Resolve mentions only against current chat membership, never global users."""

import re

from fastapi import HTTPException
from sqlalchemy import and_, delete, func, select, union
from sqlalchemy.ext.asyncio import AsyncSession

from app.models import Chat, ChatMember, ChatMessage, MessageMention, User
from app.models.chat import ChatRole, ChatType
from app.models.mention import GroupMentionRecipient
from app.models.thread import ThreadFollow
from app.repositories.block_repo import blocked_between

# Simple @username supports Unicode word characters, dots and hyphens;
# @{Name with spaces} handles existing non-simple usernames. Avoid emails,
# URLs and code snippets so e.g. @decorator does not ping an unsuspecting user.
IGNORED = re.compile(
    r"```[\s\S]*?(?:```|\Z)|~~~[\s\S]*?(?:~~~|\Z)|``[^\n]*?(?:``|(?=\n|\Z))|`[^`\n]*`?"
    r"|^(?: {4}|\t)[^\n]*"
    r"|!?\[[^\[\]\r\n]*\]\s*(?:\([^()\r\n]*(?:\([^()\r\n]*\)[^()\r\n]*)*\)|\[[^\[\]\n]*\])"
    r'|<[a-z][\w-]*\s[^<>\r\n]*>|(?:\b[a-z][a-z0-9+.-]{0,30}://|\bwww\.|\bmailto:|//)[^\s<>"`]+',
    re.IGNORECASE | re.MULTILINE,
)
MENTION = re.compile(r"(?<![\w.+\-/@\\#%=?!&])@(?:\{([^{}\r\n]{1,64})\}|([\w](?:[\w.-]{0,62}[\w])?))(?![\w@/\-]|\.[\w])")
GROUP_TOKEN = re.compile(r'''(?<![^\s(\[{«“\"'*~])@(?:channel|here)(?=$|[\s)\]}»”\"'.,!?:;…*~])''')
MAX_RESOLVED_MENTIONS = 100
GROUP_NAMES = ("channel", "here")


def parse_mentions(content: str, *, group_chat: bool) -> tuple[set[str], set[str]]:
    personal, groups = set(), set()
    cleaned = IGNORED.sub(" ", content or "")
    for match in MENTION.finditer(cleaned):
        if group_chat and match[2] in GROUP_NAMES:
            if GROUP_TOKEN.match(cleaned, match.start()):
                groups.add(match[2])
        else:
            personal.add(match[1] or match[2])
    return personal, groups


def mention_names(content: str) -> set[str]:
    return parse_mentions(content, group_chat=False)[0]


def mention_token(username: str) -> str | None:
    if username not in GROUP_NAMES and re.fullmatch(r"[\w](?:[\w.-]{0,62}[\w])?", username):
        return "@" + username
    if username and not any(character in username for character in "{}\r\n"):
        return "@{" + username + "}"
    return None


class MentionRepo:
    def __init__(self, db: AsyncSession):
        self.db = db

    async def resolve(self, chat_id: int, sender_id: int, names: set[str], previous: list[dict] | None = None,
                      old_names: set[str] | None = None):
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
        remaining = names - (old_names or set()) - {item["username"] for item in retained.values()}
        if remaining:
            rows = (await self.db.execute(
                select(User.id, User.username).join(ChatMember, ChatMember.user_id == User.id)
                .where(ChatMember.chat_id == chat_id, User.username.in_(remaining), User.id != sender_id, User.is_active.is_(True))
                .where(~blocked_between(sender_id, User.id))
                .limit(MAX_RESOLVED_MENTIONS + 1)
            )).all()
            for uid, username in rows:
                retained.setdefault(uid, {"user_id": uid, "username": username})
        if len(retained) > MAX_RESOLVED_MENTIONS:
            raise HTTPException(400, "Too many mentions in one message")
        return sorted(retained.values(), key=lambda item: item["user_id"])

    async def eligible_members(self, chat_id: int, sender_id: int) -> dict[int, int]:
        rows = await self.db.execute(
            select(ChatMember.user_id, ChatMember.id).join(User, User.id == ChatMember.user_id)
            .where(ChatMember.chat_id == chat_id, User.id != sender_id, User.is_active.is_(True),
                   User.is_bot.is_(False), ~blocked_between(sender_id, User.id))
        )
        return dict(rows.all())

    def save_group(self, message_id: int, recipients: dict[int, int]) -> None:
        self.db.add_all([GroupMentionRecipient(message_id=message_id, member_id=member_id)
                         for member_id in recipients.values()])

    async def clear_group(self, message_id: int) -> None:
        await self.db.execute(delete(GroupMentionRecipient).where(GroupMentionRecipient.message_id == message_id))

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

    async def suggestions(self, chat_id: int, requester_id: int, q: str, limit: int, *, include_groups: bool = False):
        query = select(User.id, User.username).join(ChatMember, ChatMember.user_id == User.id).where(
            ChatMember.chat_id == chat_id, User.id != requester_id, User.is_active.is_(True),
            ~blocked_between(requester_id, User.id),
        )
        if q:
            query = query.where(func.lower(User.username).contains(q.lower(), autoescape=True))
        result = await self.db.execute(query.order_by(func.lower(User.username), User.id).limit(limit * 2))
        items = []
        matching_groups = [name for name in GROUP_NAMES if name.startswith(q)] if include_groups else []
        if matching_groups and await self.db.scalar(
            select(Chat.id).join(ChatMember, ChatMember.chat_id == Chat.id)
            .where(Chat.id == chat_id, Chat.type == ChatType.group, Chat.archived.is_(False),
                   ChatMember.user_id == requester_id, ChatMember.role == ChatRole.admin,
                   select(func.count()).select_from(ChatMember).where(ChatMember.chat_id == chat_id)
                   .correlate(None).scalar_subquery() <= MAX_RESOLVED_MENTIONS + 1)
        ):
            items.extend({"user_id": None, "username": name, "token": "@" + name, "group": name}
                         for name in matching_groups)
        for uid, username in result:
            token = mention_token(username)
            if token:
                items.append({"user_id": uid, "username": username, "token": token})
        return items[:limit]

    async def inbox(self, user_id: int, cursor: int | None, limit: int):
        # Mention rows can survive leaving a chat; join current membership on
        # every query so a former member cannot read private message previews.
        mentioned = union(
            select(MessageMention.message_id).where(MessageMention.user_id == user_id),
            select(GroupMentionRecipient.message_id).join(ChatMember, ChatMember.id == GroupMentionRecipient.member_id)
            .where(ChatMember.user_id == user_id),
        ).subquery()
        query = (
            select(ChatMessage, Chat.name, Chat.type, User.username, ChatMember.last_read_message_id, ThreadFollow.last_read_reply_id)
            .join(mentioned, mentioned.c.message_id == ChatMessage.id)
            .join(Chat, Chat.id == ChatMessage.chat_id)
            .join(ChatMember, and_(ChatMember.chat_id == ChatMessage.chat_id, ChatMember.user_id == user_id))
            .join(User, User.id == ChatMessage.sender_id)
            .outerjoin(ThreadFollow, and_(ThreadFollow.user_id == user_id, ThreadFollow.chat_id == ChatMessage.chat_id,
                                           ThreadFollow.root_id == ChatMessage.thread_root_id))
            .where(ChatMessage.is_deleted.is_(False), ~blocked_between(user_id, ChatMessage.sender_id))
        )
        if cursor is not None:
            query = query.where(ChatMessage.id < cursor)
        return (await self.db.execute(query.order_by(ChatMessage.id.desc()).limit(limit))).all()
