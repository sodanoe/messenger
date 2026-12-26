"""Bot lifecycle and scoped token management independent of human sessions."""
import hashlib
import secrets
from datetime import datetime, timedelta, timezone

from fastapi import HTTPException
from sqlalchemy import func, select
from sqlalchemy.exc import IntegrityError
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.config import settings
from app.models.bot_token import BotToken
from app.models.user import User
from app.services.admin_audit import audit

SCOPE_BITS = {"chats:read": 1, "messages:read": 2, "messages:write": 4}
TOKEN_PREFIX = "msng_bot_"
# A bot is never eligible for password verification; this sentinel is not a hash.
BOT_PASSWORD_SENTINEL = "!non-interactive-bot"


def token_digest(secret: str) -> str:
    return hashlib.sha256(secret.encode("ascii")).hexdigest()


class BotService:
    def __init__(self, db: AsyncSession):
        self.db = db

    @staticmethod
    def render_bot(bot: User) -> dict:
        return {"id": bot.id, "username": bot.username, "is_active": bot.is_active, "deactivated_at": bot.deactivated_at}

    @staticmethod
    def render_token(token: BotToken) -> dict:
        status = "revoked" if token.revoked_at else "expired" if token.expires_at <= datetime.now(timezone.utc) else "active"
        return {
            "id": token.id, "name": token.name, "prefix": token.prefix,
            "scopes": [scope for scope, bit in SCOPE_BITS.items() if token.scope_mask & bit],
            "created_at": token.created_at, "expires_at": token.expires_at,
            "revoked_at": token.revoked_at, "status": status,
        }

    async def require_bot(self, bot_id: int, *, lock: bool = False) -> User:
        stmt = select(User).where(User.id == bot_id, User.is_bot.is_(True))
        if lock:
            stmt = stmt.with_for_update().execution_options(populate_existing=True)
        bot = await self.db.scalar(stmt)
        if bot is None:
            raise HTTPException(404, "Bot not found")
        return bot

    async def list_bots(self, q: str, cursor: int | None, limit: int) -> dict:
        stmt = select(User).where(User.is_bot.is_(True))
        if q:
            stmt = stmt.where(User.username.icontains(q, autoescape=True))
        if cursor is not None:
            stmt = stmt.where(User.id < cursor)
        bots = list(await self.db.scalars(stmt.order_by(User.id.desc()).limit(limit + 1)))
        return {"bots": [self.render_bot(bot) for bot in bots[:limit]], "next_cursor": bots[limit-1].id if len(bots) > limit else None}

    async def create(self, username: str, actor_id: int) -> dict:
        if username == settings.ADMIN_USERNAME:
            raise HTTPException(409, "Username already taken")
        bot = User(username=username, password_hash=BOT_PASSWORD_SENTINEL, is_bot=True, show_last_seen=False)
        self.db.add(bot)
        try:
            await self.db.flush()
        except IntegrityError:
            await self.db.rollback()
            raise HTTPException(409, "Username already taken") from None
        audit(self.db, actor_id, "bot.create", bot.id)
        await self.db.commit()
        return self.render_bot(bot)

    async def list_tokens(self, bot_id: int, cursor: int | None, limit: int) -> dict:
        await self.require_bot(bot_id)
        stmt = select(BotToken).where(BotToken.bot_id == bot_id)
        if cursor is not None:
            stmt = stmt.where(BotToken.id < cursor)
        tokens = list(await self.db.scalars(stmt.order_by(BotToken.id.desc()).limit(limit + 1)))
        return {"tokens": [self.render_token(token) for token in tokens[:limit]], "next_cursor": tokens[limit-1].id if len(tokens) > limit else None}

    async def issue(self, bot_id: int, name: str, scopes: list[str], ttl_days: int, actor_id: int) -> dict:
        bot = await self.require_bot(bot_id, lock=True)
        if not bot.is_active:
            raise HTTPException(409, "Bot is inactive")
        now = datetime.now(timezone.utc)
        active = await self.db.scalar(select(func.count(BotToken.id)).where(
            BotToken.bot_id == bot_id, BotToken.revoked_at.is_(None), BotToken.expires_at > now,
        ))
        if active >= 20:
            raise HTTPException(409, "Revoke a token before issuing another")
        secret = TOKEN_PREFIX + secrets.token_urlsafe(32)
        token = BotToken(bot_id=bot_id, name=name.strip(), token_hash=token_digest(secret),
                         prefix=secret[:17], scope_mask=sum(SCOPE_BITS[scope] for scope in scopes),
                         expires_at=now + timedelta(days=ttl_days))
        self.db.add(token)
        await self.db.flush()
        audit(self.db, actor_id, "token.issue", token.id, bot_id=bot_id, ttl_hours=ttl_days * 24)
        await self.db.commit()
        return {**self.render_token(token), "token": secret}

    async def revoke(self, bot_id: int, token_id: int, actor_id: int) -> None:
        await self.require_bot(bot_id, lock=True)
        token = await self.db.scalar(select(BotToken).where(BotToken.bot_id == bot_id, BotToken.id == token_id))
        if token is None:
            raise HTTPException(404, "Token not found")
        if token.revoked_at is None:
            token.revoked_at = datetime.now(timezone.utc)
            audit(self.db, actor_id, "token.revoke", token_id, bot_id=bot_id)
        await self.db.commit()
