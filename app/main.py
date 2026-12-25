import asyncio
import logging
import os
from contextlib import asynccontextmanager

from fastapi import FastAPI
from fastapi.staticfiles import StaticFiles

from app.core.redis_client import close_redis
from app.routers import (
    admin,
    auth,
    chat,
    contacts,
    emojis,
    health,
    media,
    members,
    messages,
    reactions,
    users,
    ws,
)
from app.services.emoji_service import EMOJI_DIR

logger = logging.getLogger(__name__)


async def _media_cleanup_loop() -> None:
    """Удаляет медиафайлы старше MEDIA_TTL_DAYS раз в 24 часа."""
    await asyncio.sleep(10)
    while True:
        try:
            from app.core.database import AsyncSessionLocal
            from app.services.media_service import MediaService

            async with AsyncSessionLocal() as db:
                deleted = await MediaService(db).cleanup_old_files()
                if deleted:
                    logger.info("Media cleanup: removed %s files", deleted)
        except Exception:
            logger.exception("Media cleanup error")
        await asyncio.sleep(86400)


@asynccontextmanager
async def lifespan(app: FastAPI):
    from app.core.database import AsyncSessionLocal
    from app.ws.pubsub import start_listener

    async with AsyncSessionLocal() as db:
        await health.check_key(db, allow_empty_schema=True)
    ready = asyncio.Event()
    pubsub_task = asyncio.create_task(start_listener(ready))
    try:
        await asyncio.wait_for(ready.wait(), timeout=10)
    except BaseException:
        pubsub_task.cancel()
        raise
    cleanup_task = asyncio.create_task(_media_cleanup_loop())

    yield

    cleanup_task.cancel()
    pubsub_task.cancel()
    try:
        await asyncio.gather(cleanup_task, pubsub_task, return_exceptions=True)
    except asyncio.CancelledError:
        pass

    await close_redis()


app = FastAPI(title="Messenger API", lifespan=lifespan)

app.include_router(health.router)
app.include_router(auth.router)
app.include_router(contacts.router)
app.include_router(users.router)
app.include_router(ws.router)
os.makedirs(EMOJI_DIR, exist_ok=True)
app.mount("/media/emojis", StaticFiles(directory=EMOJI_DIR), name="emojis")
app.include_router(media.router)
app.include_router(admin.router)
app.include_router(emojis.router)
# ── chat domain (все под /chats/...) ──────────
app.include_router(chat.router)
app.include_router(messages.router)
app.include_router(members.router)
app.include_router(reactions.router)
