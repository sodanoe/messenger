import asyncio
import logging
import os
from contextlib import asynccontextmanager

from fastapi import FastAPI
from fastapi.exceptions import RequestValidationError

from app.core.api_docs import install_docs
from app.core.branding import BRAND_NAME
from app.core.config import settings
from app.core.api_errors import ERROR_RESPONSES, install_dependency_error_handlers, install_v1_error_handlers, legacy_validation_error
from app.core.redis_client import close_redis
from app.core.public_stickers import PublicStickers
from app.core.security_headers import SecurityHeadersMiddleware
from app.routers import (
    admin,
    admin_bots,
    bots,
    auth,
    chat,
    chat_categories,
    channels,
    contacts,
    emojis,
    health,
    incoming_webhooks,
    media,
    members,
    mentions,
    messages,
    reactions,
    rich_messages,
    push,
    saved,
    pins,
    search,
    threads,
    users,
    ws,
)
from app.services.emoji_service import EMOJI_DIR

logger = logging.getLogger(__name__)


async def _media_cleanup_loop() -> None:
    """Reclaim expired and abandoned uploads every hour."""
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
        try:
            from app.core.database import AsyncSessionLocal
            from app.services.push_enrollment import cleanup_expired_subscriptions
            from app.services.push_queue import cleanup_push_queue

            async with AsyncSessionLocal() as db:
                await cleanup_expired_subscriptions(db)
                await cleanup_push_queue(db)
        except Exception:
            logger.exception("Push enrollment cleanup error")
        await asyncio.sleep(3600)


@asynccontextmanager
async def lifespan(app: FastAPI):
    from app.core.database import AsyncSessionLocal
    from app.ws.pubsub import start_listener
    from app.ws.manager import manager

    async with AsyncSessionLocal() as db:
        await health.check_schema_before_start(db)
        await health.check_key(db, allow_empty_schema=True)
        await health.check_totp_keys(db, allow_empty_schema=True)
        await health.check_rich_keys(db, allow_empty_schema=True)
    manager.start_factor_gate()
    ready = asyncio.Event()
    pubsub_task = asyncio.create_task(start_listener(ready))
    try:
        await asyncio.wait_for(ready.wait(), timeout=10)
    except BaseException:
        pubsub_task.cancel()
        await manager.close_factor_gate()
        raise
    tasks = [asyncio.create_task(_media_cleanup_loop()), pubsub_task]
    if settings.OUTGOING_WEBHOOK_ALLOWED_HOSTS:
        from app.services.outgoing_webhook_worker import outgoing_loop
        tasks.append(asyncio.create_task(outgoing_loop()))

    try:
        yield
    finally:
        for task in tasks:
            task.cancel()
        try:
            await asyncio.gather(*tasks, return_exceptions=True)
        except asyncio.CancelledError:
            pass
        await manager.close_factor_gate()
        if settings.WS_FACTOR_GATE_TELEMETRY:
            manager.log_factor_gate_totals()
        await close_redis()


# Both API surfaces share the same routers, services and root lifespan.
def _include_application_routes(target: FastAPI) -> None:
    for router in (auth, contacts, users, ws):
        target.include_router(router.router)
    target.mount("/media/emojis", PublicStickers(directory=EMOJI_DIR), name="emojis")
    for router in (media, admin, admin_bots, emojis, chat, chat_categories, channels, messages, members, reactions, mentions, search, threads, saved, pins):
        target.include_router(router.router)


app = FastAPI(title=f"{BRAND_NAME} API (legacy)", lifespan=lifespan, docs_url=None, redoc_url=None)
app.add_middleware(SecurityHeadersMiddleware)
install_dependency_error_handlers(app, legacy=True)
app.add_exception_handler(RequestValidationError, legacy_validation_error)
install_docs(app)
app.include_router(health.router)
os.makedirs(EMOJI_DIR, exist_ok=True)
_include_application_routes(app)

# A sub-application keeps its own OpenAPI schema and Swagger UI. It uses
# the root app's lifespan and shared dependencies, not separate services.
api_v1 = FastAPI(title=f"{BRAND_NAME} API", version="1.0.0", responses=ERROR_RESPONSES, docs_url=None, redoc_url=None)
install_docs(api_v1)
install_v1_error_handlers(api_v1)
_include_application_routes(api_v1)
api_v1.include_router(bots.router)
api_v1.include_router(incoming_webhooks.router)
api_v1.include_router(rich_messages.router)
api_v1.include_router(push.router)
app.mount("/api/v1", api_v1, name="api-v1")
