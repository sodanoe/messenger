"""Read-only probes. Never expose dependency errors or message contents."""

import asyncio
import os
from pathlib import Path

from fastapi import APIRouter, HTTPException
from sqlalchemy import select, text

from app.core.config import settings
from app.core.database import AsyncSessionLocal
from app.core.redis_client import get_redis
from app.crypto.service import decrypt_text, validate_key
from app.models import ChatMessage, OutgoingWebhook, User
from app.scripts.bootstrap_db import REVISION

router = APIRouter(prefix="/health", tags=["health"])


async def check_key(db, *, allow_empty_schema=False):
    validate_key()
    if allow_empty_schema and not await db.scalar(
        text("SELECT to_regclass('chat_messages')")
    ):
        # First installation runs bootstrap in the container after startup.
        return
    samples = await db.scalars(
        select(ChatMessage.content_encrypted)
        .where(ChatMessage.content_encrypted != "")
        .order_by(ChatMessage.id.desc())
        .limit(3)
    )
    found = False
    for sample in samples:
        found = True
        try:
            decrypt_text(sample)
            return
        except Exception:
            continue
    if found:
        raise RuntimeError(
            "Cannot read message sample. Verify CRYPTO_KEY before starting"
        )
    # A configured integration can exist before the first message.
    if await db.scalar(text("SELECT to_regclass('outgoing_webhooks')")):
        key_sample = await db.scalar(select(OutgoingWebhook.secret_encrypted).limit(1))
        if key_sample:
            try:
                decrypt_text(key_sample)
            except Exception:
                raise RuntimeError("Cannot read signing key sample. Verify CRYPTO_KEY before starting") from None


async def check_dependencies():
    async with AsyncSessionLocal() as db:
        if await db.scalar(text("SELECT version_num FROM alembic_version")) != REVISION:
            raise RuntimeError("Unexpected database revision")
        # A migrated but uninitialized database must not receive client traffic.
        # The primary owner is identified by the configured username, not is_admin.
        if await db.scalar(select(User.id).where(
            User.username == settings.ADMIN_USERNAME,
            User.is_active.is_(True),
            User.is_bot.is_(False),
        )) is None:
            raise RuntimeError("Primary owner unavailable")
        await check_key(db)
    if not await get_redis().ping():
        raise RuntimeError("Redis unavailable")
    directory = Path(settings.MEDIA_DIR)
    if not directory.is_dir() or not os.access(directory, os.W_OK | os.X_OK):
        raise RuntimeError("Media directory unavailable")


@router.get("/live")
async def live():
    return {"status": "ok"}


@router.get("/ready")
async def ready():
    try:
        await asyncio.wait_for(check_dependencies(), timeout=3)
    except Exception:
        raise HTTPException(503, "Not ready") from None
    return {"status": "ready"}
