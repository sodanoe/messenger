"""Presence is a set of expiring device leases, not just a Redis key."""

import logging
import time
from datetime import datetime

from sqlalchemy import or_, update
from sqlalchemy.exc import SQLAlchemyError

from app.core.database import AsyncSessionLocal
from app.models.user import User

logger = logging.getLogger(__name__)


async def online_ids(redis, user_ids: list[int]) -> set[int]:
    if not user_ids:
        return set()
    cutoff = f"({int(time.time())}"
    pipe = redis.pipeline(transaction=False)
    for uid in user_ids:
        pipe.zcount(f"ws:online:{uid}", cutoff, "+inf")
    return {uid for uid, active in zip(user_ids, await pipe.execute()) if active}


async def record_last_activity(user_id: int, at: datetime) -> None:
    """Persist only real observed activity, never rewind on stale device cleanup."""
    try:
        async with AsyncSessionLocal() as db:
            await db.execute(
                update(User).where(
                    User.id == user_id,
                    or_(User.last_activity_at.is_(None), User.last_activity_at < at),
                ).values(last_activity_at=at, last_seen=User.last_seen)
            )
            await db.commit()
    except SQLAlchemyError:
        # Presence leases still work when optional activity persistence fails.
        logger.exception("Could not persist presence activity for user_id=%s", user_id)
