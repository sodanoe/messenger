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
from app.models.totp import TotpCredential
from app.crypto.totp import decrypt_seed
from app.crypto.rich import async_decrypt_rich_document
from app.scripts.bootstrap_db import REVISION

router = APIRouter(prefix="/health", tags=["health"])


class SchemaCompatibilityError(RuntimeError):
    pass


async def check_schema_before_start(db):
    # Startup, not just readiness: a running candidate must never serve an
    # incompatible schema. A genuinely empty database is permitted for bootstrap.
    if not await db.scalar(text("SELECT to_regclass('alembic_version')")):
        if await db.scalar(text("SELECT to_regclass('users')")):
            raise SchemaCompatibilityError("Unknown initialized database revision; do not start an older API over this database")
        return
    if await db.scalar(text("SELECT version_num FROM alembic_version")) != REVISION:
        raise SchemaCompatibilityError("Unexpected database revision; do not start an older API over this database")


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


async def check_totp_keys(db, *, full=False, allow_empty_schema=False):
    """Bounded live probe; complete, read-only batched candidate/restore proof."""
    if allow_empty_schema and not await db.scalar(text("SELECT to_regclass('user_totp')")):
        return
    base = select(TotpCredential.user_id, TotpCredential.credential_id, TotpCredential.ciphertext)
    cursor = 0
    readable = False
    while True:
        rows = (await db.execute(base.where(TotpCredential.user_id > cursor)
                                  .order_by(TotpCredential.user_id).limit(128 if full else 3))).all()
        if not rows:
            return
        for uid, credential_id, ciphertext in rows:
            try:
                decrypt_seed(uid, credential_id, ciphertext)
                readable = True
            except Exception:
                # Report no account identifiers, values or cryptographic errors.
                if full:
                    raise RuntimeError("Cannot read an enrolled TOTP factor; verify backup and CRYPTO_KEY") from None
        if not full:
            if not readable:
                raise RuntimeError("Cannot read TOTP factor sample; verify CRYPTO_KEY") from None
            return
        cursor = rows[-1][0]


async def check_rich_keys(db, *, full=False, allow_empty_schema=False):
    """Bounded live sample and complete offline keyset-batched integrity scan."""
    if allow_empty_schema and not await db.scalar(text("SELECT to_regclass('chat_messages')")):
        return
    base = select(
        ChatMessage.id, ChatMessage.chat_id, ChatMessage.sender_id,
        ChatMessage.content_encrypted, ChatMessage.rich_content_encrypted,
    ).where(ChatMessage.rich_content_encrypted.is_not(None))
    cursor = 0
    while True:
        query = base.where(ChatMessage.id > cursor).order_by(ChatMessage.id).limit(32) if full else (
            base.order_by(ChatMessage.id.desc()).limit(3)
        )
        rows = (await db.execute(query)).all()
        if not rows:
            return
        for row in rows:
            try:
                await async_decrypt_rich_document(*row)
            except Exception:
                raise RuntimeError("Cannot read rich message content; verify backup and CRYPTO_KEY") from None
        if not full:
            return
        cursor = rows[-1][0]


async def check_dependencies(*, full_totp=False, full_rich=False):
    async with AsyncSessionLocal() as db:
        if await db.scalar(text("SELECT version_num FROM alembic_version")) != REVISION:
            raise SchemaCompatibilityError("Unexpected database revision; do not start an older API over this database")
        # A migrated but uninitialized database must not receive client traffic.
        # The primary owner is identified by the configured username, not is_admin.
        if await db.scalar(select(User.id).where(
            User.username == settings.ADMIN_USERNAME,
            User.is_active.is_(True),
            User.is_bot.is_(False),
        )) is None:
            raise RuntimeError("Primary owner unavailable")
        await check_key(db)
        await check_totp_keys(db, full=full_totp)
        await check_rich_keys(db, full=full_rich)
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
