import logging
import re

from fastapi import APIRouter, Query, WebSocket

from app.core.redis_client import get_redis
from app.core.database import AsyncSessionLocal
from app.core.jwt import valid_factor_epoch
from app.repositories.user_repo import UserRepository
from app.schemas.ws import server_event_schema
from app.services.token_service import session_active
from app.ws.session import WsSession

logger = logging.getLogger(__name__)

router = APIRouter(tags=["websocket"])


@router.get("/ws/schema.json", response_model=None, summary="WebSocket server event JSON Schema")
async def websocket_schema() -> dict:
    return server_event_schema()


@router.websocket("/ws")
async def websocket_endpoint(
    ws: WebSocket,
    ticket: str = Query(..., description="One-time WS ticket from /auth/ws/ticket"),
) -> None:
    # ── Auth ─────────────────────────────────────────────────────────
    if not re.fullmatch(r"[a-f0-9]{32}", ticket):
        await ws.close(code=1008)
        return
    redis = get_redis()
    user_id_str = await redis.getdel(f"ws:ticket:{ticket}")
    if not user_id_str or ":" not in user_id_str:
        await ws.close(code=1008)
        return

    parts = user_id_str.split(":")
    if len(parts) not in (2, 3):
        await ws.close(code=1008)
        return
    uid, ws.state.sid = parts[:2]
    raw_epoch = parts[2] if len(parts) == 3 else "0"
    if (not re.fullmatch(r"[1-9][0-9]{0,9}", uid) or int(uid) > 2147483647
            or not ws.state.sid or len(ws.state.sid) > 128
            or not re.fullmatch(r"0|[1-9][0-9]{0,18}", raw_epoch)
            or not valid_factor_epoch(int(raw_epoch))):
        await ws.close(code=1008)
        return
    ws.state.factor_epoch = int(raw_epoch)
    if not await session_active(redis, int(uid), ws.state.sid):
        await ws.close(code=1008)
        return
    async with AsyncSessionLocal() as db:
        user = await UserRepository(db).get_by_id(int(uid))
        if user is None or not user.is_active or user.is_bot or user.factor_session_epoch != ws.state.factor_epoch:
            await ws.close(code=1008)
            return
    session = WsSession(int(uid), ws, redis)

    # ── Connect ──────────────────────────────────────────────────────

    # ── Receive loop ─────────────────────────────────────────────────
    try:
        await session.connect()
        await session.run()
    except Exception as exc:
        logger.warning("WS error user_id=%s: %s", session.user_id, exc)

    # ── Cleanup ──────────────────────────────────────────────────────
    finally:
        await session.cleanup()
