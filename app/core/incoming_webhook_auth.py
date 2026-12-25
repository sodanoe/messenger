"""A webhook credential authorizes only delivery into its fixed conversation."""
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
from app.models.incoming_webhook import IncomingWebhook
from app.models.user import User
from app.services.bot_service import token_digest
from app.services.incoming_webhook_service import TOKEN_PREFIX

incoming_bearer = HTTPBearer(scheme_name="IncomingWebhookToken", auto_error=False)


@dataclass(frozen=True)
class IncomingPrincipal:
    hook_id: int
    bot_id: int
    chat_id: int


async def get_incoming_webhook(
    request: Request,
    credentials: HTTPAuthorizationCredentials | None = Depends(incoming_bearer),
    db: AsyncSession = Depends(get_db),
) -> IncomingPrincipal:
    redis = get_redis()
    ip = request.client.host if request.client else "unknown"
    await rate_limit(redis, f"incoming:attempts:{ip}", 600)
    secret = credentials.credentials if credentials else ""
    hook = None
    if re.fullmatch(TOKEN_PREFIX + r"[A-Za-z0-9_-]{43}", secret):
        hook = await db.scalar(select(IncomingWebhook).join(User, User.id == IncomingWebhook.bot_id).where(
            IncomingWebhook.token_hash == token_digest(secret), IncomingWebhook.revoked_at.is_(None),
            IncomingWebhook.expires_at > datetime.now(timezone.utc), User.is_bot.is_(True), User.is_active.is_(True),
        ))
    if hook is None:
        await rate_limit(redis, f"incoming:invalid:{ip}", 30)
        raise HTTPException(401, "Invalid webhook token", headers={"WWW-Authenticate":"Bearer"})
    await rate_limit(redis, f"incoming:hook:{hook.id}", 60)
    return IncomingPrincipal(hook.id, hook.bot_id, hook.chat_id)
