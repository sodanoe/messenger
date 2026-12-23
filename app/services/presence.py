"""Presence is a set of expiring device leases, not just a Redis key."""

import time


async def online_ids(redis, user_ids: list[int]) -> set[int]:
    if not user_ids:
        return set()
    cutoff = f"({int(time.time())}"
    pipe = redis.pipeline(transaction=False)
    for uid in user_ids:
        pipe.zcount(f"ws:online:{uid}", cutoff, "+inf")
    return {uid for uid, active in zip(user_ids, await pipe.execute()) if active}
