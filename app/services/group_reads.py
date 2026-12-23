"""Group read positions. Redis holds IDs only, never message text."""

import logging

from redis.exceptions import RedisError

from app.core.redis_client import get_redis

logger = logging.getLogger(__name__)


def _key(chat_id: int) -> str:
    return f"chat:reads:{chat_id}"


async def start_tracking(chat_id: int, message_id: int) -> None:
    # Called under the chat lock. Historical messages start out as read.
    # An aborted insert leaves only a harmless lower bound (IDs never repeat).
    try:
        await get_redis().hsetnx(_key(chat_id), "start", message_id - 1)
    except RedisError:
        logger.exception("Could not initialize group read tracking")


async def positions(chat_ids: list[int], user_id: int) -> dict[int, int]:
    if not chat_ids:
        return {}
    pipe = get_redis().pipeline(transaction=False)
    for cid in chat_ids:
        pipe.hmget(_key(cid), ["start", str(user_id)])
    values = await pipe.execute()
    return {
        cid: max(int(start or 0), int(through or 0))
        for cid, (start, through) in zip(chat_ids, values)
        if start is not None or through is not None
    }


async def record(chat_id: int, user_id: int, through: int) -> None:
    # Writers take the same PostgreSQL lock before comparing and advancing.
    await get_redis().hset(_key(chat_id), str(user_id), through)


async def forget(chat_id: int, user_id: int | None = None) -> None:
    try:
        if user_id is None:
            await get_redis().delete(_key(chat_id))
        else:
            await get_redis().hdel(_key(chat_id), str(user_id))
    except RedisError:
        logger.exception("Could not discard obsolete group read position")
