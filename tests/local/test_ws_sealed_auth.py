"""Actual Redis SessionStore authority, no Pub/Sub revocation signal required."""
import asyncio
import json
import os
import secrets
import time

import httpx
import pytest
from redis import Redis
from websockets.exceptions import ConnectionClosed
from websockets.sync.client import connect

from tests.local.guard import require_local_qa


def test_sealed_redis_authority_matches_sibling_revoke_and_expiry(local_client, local_admin):
    from app.core.jwt import decode_access_token_with_epoch
    from app.services.session_store import SessionStore, refresh_key, version_key
    from app.services.token_service import active_egress_sessions, session_active
    from redis.asyncio import Redis as AsyncRedis

    require_local_qa(os.environ)
    invite = local_client.post("/auth/invite", headers={
        "Authorization": f"Bearer {local_admin}",
    }).raise_for_status().json()["code"]
    username, password = "qa_sealed_" + secrets.token_hex(5), secrets.token_hex(18)
    registration = local_client.post("/auth/register", json={
        "username": username, "password": password, "invite_code": invite,
    }).raise_for_status().json()["access_token"]
    uid, stale, epoch = decode_access_token_with_epoch(registration)
    assert epoch == 0
    with httpx.Client(base_url=os.environ["SECOND_BASE_URL"], trust_env=False, timeout=15) as peer:
        fresh = peer.post("/auth/login", json={"username": username, "password": password}).raise_for_status().json()["access_token"]
        other_uid, sibling, other_epoch = decode_access_token_with_epoch(fresh)
        assert uid == other_uid and sibling != stale and other_epoch == 0
        pairs = ((uid, stale), (uid, sibling), (uid, "missing-" + secrets.token_hex(8)))

        async def compare_and_revoke():
            async with AsyncRedis.from_url(os.environ["REDIS_URL"], decode_responses=True) as redis:
                assert await redis.get(version_key(uid)) is None  # legacy generation default
                before = await redis.pttl(refresh_key(uid, sibling))
                assert before > 0
                expected = {pair for pair in pairs if await session_active(redis, *pair)}
                assert expected == {(uid, stale), (uid, sibling)}
                assert await active_egress_sessions(redis, pairs) == expected
                after = await redis.pttl(refresh_key(uid, sibling))
                assert 0 < after <= before  # read does not extend refresh TTL
                # SessionStore mutation deliberately does NOT publish revoke:
                # actual old socket keeps its queued event until writer check.
                assert await SessionStore(redis).revoke_others(uid, sibling)
                assert await redis.get(version_key(uid))
                expected = {pair for pair in pairs if await session_active(redis, *pair)}
                assert expected == {(uid, sibling)}
                assert await active_egress_sessions(redis, pairs) == expected
                assert 0 < await redis.pttl(refresh_key(uid, sibling)) <= before

        async def expire_sibling():
            async with AsyncRedis.from_url(os.environ["REDIS_URL"], decode_responses=True) as redis:
                assert await redis.pexpire(refresh_key(uid, sibling), 100)
                await asyncio.sleep(.175)
                assert not await session_active(redis, uid, sibling)
                assert await active_egress_sessions(redis, pairs) == set()

        def ticket(api, token):
            return api.post("/auth/ws/ticket", headers={
                "Authorization": f"Bearer {token}",
            }).raise_for_status().json()["ticket"]

        base = os.environ["BASE_URL"].replace("http://", "ws://", 1)
        second = os.environ["SECOND_BASE_URL"].replace("http://", "ws://", 1)
        with (
            connect(base + "/ws?ticket=" + ticket(local_client, registration), open_timeout=10, close_timeout=2) as old_ws,
            connect(second + "/ws?ticket=" + ticket(peer, fresh), open_timeout=10, close_timeout=2) as sibling_ws,
            Redis.from_url(os.environ["REDIS_URL"], decode_responses=True) as redis,
        ):
            for ws in (old_ws, sibling_ws):
                ws.send("ping:sync")
                deadline = time.monotonic() + 5
                while time.monotonic() < deadline:
                    if json.loads(ws.recv(timeout=max(.001, deadline - time.monotonic()))).get("type") == "pong":
                        break
                else:
                    raise AssertionError("Synthetic initial socket missing pong")

            asyncio.run(compare_and_revoke())

            def emit():
                mark = secrets.token_hex(8)
                redis.publish("ws:events:v2", json.dumps([[uid], {
                    "type": "totp_security_updated", "user_id": uid, "qa_marker": mark,
                }]))
                return mark

            def closed_without_frame(ws, mark):
                deadline = time.monotonic() + 7
                with pytest.raises(ConnectionClosed):
                    while True:
                        frame = json.loads(ws.recv(timeout=max(.001, deadline - time.monotonic())))
                        assert frame.get("qa_marker") != mark, "revoked SID disclosed protected frame"
                        assert time.monotonic() < deadline

            mark = emit()
            closed_without_frame(old_ws, mark)
            deadline = time.monotonic() + 5
            while time.monotonic() < deadline:
                if json.loads(sibling_ws.recv(timeout=max(.001, deadline - time.monotonic()))).get("qa_marker") == mark:
                    break
            else:
                raise AssertionError("Active sibling lost private event")
            asyncio.run(expire_sibling())
            closed_without_frame(sibling_ws, emit())
