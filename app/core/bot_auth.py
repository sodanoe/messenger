"""Machine tokens are accepted exclusively by explicitly scoped bot routes."""
import re
from dataclasses import dataclass
from datetime import datetime, timezone

from fastapi import Depends, HTTPException, Request
from fastapi.security import HTTPAuthorizationCredentials, HTTPBearer
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.database import get_db
from app.core.rate_limit import rate_limit
from app.core.redis_client import get_redis
from app.models.bot_token import BotToken
from app.models.user import User
from app.services.bot_service import SCOPE_BITS, TOKEN_PREFIX, token_digest

bot_bearer = HTTPBearer(scheme_name="BotToken", auto_error=False)


@dataclass(frozen=True)
class BotPrincipal:
    user_id: int
    scope_mask: int

    def require(self, scope: str) -> None:
        if not self.scope_mask & SCOPE_BITS[scope]:
            raise HTTPException(403, "Token scope does not permit this operation")


async def get_bot(
    request: Request,
    credentials: HTTPAuthorizationCredentials | None = Depends(bot_bearer),
    db: AsyncSession = Depends(get_db),
) -> BotPrincipal:
    redis = get_redis()
    ip = request.client.host if request.client else "unknown"
    await rate_limit(redis, f"bot:attempts:{ip}", 600)
    secret = credentials.credentials if credentials else ""
    token = None
    if re.fullmatch(TOKEN_PREFIX + r"[A-Za-z0-9_-]{43}", secret):
        token = await db.scalar(select(BotToken).join(User, User.id == BotToken.bot_id).where(
            BotToken.token_hash == token_digest(secret), BotToken.revoked_at.is_(None),
            BotToken.expires_at > datetime.now(timezone.utc), User.is_bot.is_(True), User.is_active.is_(True),
        ))
    if token is None:
        await rate_limit(redis, f"bot:invalid:{ip}", 30)
        raise HTTPException(401, "Invalid bot token", headers={"WWW-Authenticate": "Bearer"})
    await rate_limit(redis, f"bot:token:{token.id}", 120)
    return BotPrincipal(token.bot_id, token.scope_mask)
