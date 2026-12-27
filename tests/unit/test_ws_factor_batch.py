"""Fresh closed batches never cache a successful egress decision."""
import asyncio
from unittest.mock import AsyncMock, Mock, patch

import pytest

from app.ws.factor_gate import Decision, FactorEpochBatcher


async def all_sessions(pairs):
    return set(pairs)


def pg_gate(lookup, **kwargs):
    return FactorEpochBatcher(lookup, redis_lookup=all_sessions, **kwargs)


def check(gate, uid, epoch):
    return gate.check(uid, f"sid-{uid}", epoch)


def test_batch_compares_distinct_epochs_and_denies_missing_user():
    async def exercise():
        lookup = AsyncMock(return_value={42: 7})
        gate = pg_gate(lookup, coalesce=0)
        try:
            answers = await asyncio.gather(
                check(gate, 42, 6), check(gate, 42, 7), check(gate, 99, 0),
            )
            assert answers == [Decision.DENIED, Decision.ALLOWED, Decision.DENIED]
            lookup.assert_awaited_once_with((42, 99))
            assert gate.stats["sql_users"] == 2 and gate.stats["sql_requests"] == 3
            # A second frame, even for an identical user and epoch, must not
            # reuse the previous successful read.
            lookup.return_value = {42: 8}
            assert await check(gate, 42, 7) is Decision.DENIED
            assert lookup.await_count == 2
        finally:
            await gate.close()

    asyncio.run(exercise())


def test_late_frame_cannot_join_inflight_read_even_for_same_uid():
    async def exercise():
        entered, release = asyncio.Event(), asyncio.Event()
        persisted = 0
        reads = []

        async def lookup(ids):
            snapshot = {uid: persisted for uid in ids}
            reads.append((ids, snapshot))
            if len(reads) == 1:
                entered.set()
                await release.wait()
            return snapshot

        gate = pg_gate(lookup, coalesce=0)
        first = asyncio.create_task(check(gate, 42, 0))
        try:
            await asyncio.wait_for(entered.wait(), 1)
            persisted = 1  # committed MFA change while earlier SQL is in flight
            later = await asyncio.wait_for(asyncio.gather(check(gate, 42, 0), check(gate, 42, 1)), 1)
            assert later == [Decision.DENIED, Decision.ALLOWED]
            assert reads == [((42,), {42: 0}), ((42,), {42: 1})]
            assert not first.done()
            release.set()
            # This frame was already authorized at its earlier SQL snapshot;
            # only that frame can complete, never either later request.
            assert await first is Decision.ALLOWED
        finally:
            release.set()
            await gate.close()

    asyncio.run(exercise())


def test_batch_awaiter_cancelled_before_query_result_never_gets_success():
    async def exercise():
        entered, release, completed = asyncio.Event(), asyncio.Event(), asyncio.Event()
        reads = []

        async def lookup(ids):
            reads.append(ids)
            if len(reads) == 1:
                entered.set()
                await release.wait()
                completed.set()
            return {uid: 0 for uid in ids}

        gate = pg_gate(lookup, coalesce=0)
        first = asyncio.create_task(check(gate, 42, 0))
        try:
            await asyncio.wait_for(entered.wait(), 1)
            first.cancel()
            with pytest.raises(asyncio.CancelledError):
                await first
            release.set()
            await asyncio.wait_for(completed.wait(), 1)
            assert first.cancelled()
            assert await check(gate, 42, 0) is Decision.ALLOWED
            assert reads == [(42,), (42,)]
        finally:
            release.set()
            await gate.close()

    asyncio.run(exercise())


def test_batch_bounds_distinct_users_parallel_queries_and_pending():
    async def exercise():
        entered, release = asyncio.Event(), asyncio.Event()
        active = peak = 0
        reads = []

        async def lookup(ids):
            nonlocal active, peak
            reads.append(ids)
            assert len(ids) <= 32
            active += 1
            peak = max(peak, active)
            if active == 3:
                entered.set()
            try:
                await release.wait()
                return {uid: 0 for uid in ids}
            finally:
                active -= 1

        gate = pg_gate(lookup, coalesce=0)
        calls = [asyncio.create_task(check(gate, uid, 0)) for uid in range(1, 101)]
        try:
            await asyncio.wait_for(entered.wait(), 1)
            assert len(reads) == 3 and peak == 3
            release.set()
            assert await asyncio.wait_for(asyncio.gather(*calls), 1) == [Decision.ALLOWED] * 100
            assert len(reads) == 4 and peak == 3 and active == 0
            assert gate.stats["sql_batches"] == 4
            assert gate.stats["sql_users"] == 100
            assert gate.stats["sql_peak_users"] == 32
            assert gate.stats["sql_inflight_peak"] == 3
        finally:
            release.set()
            await gate.close()

    asyncio.run(exercise())


def test_batch_request_cap_also_applies_to_one_user_and_shutdown_before_dispatch():
    async def exercise():
        lookup = AsyncMock(return_value={42: 0})
        gate = pg_gate(lookup, coalesce=0)
        try:
            assert await asyncio.gather(*(check(gate, 42, 0) for _ in range(65))) == [Decision.ALLOWED] * 65
            assert lookup.await_count == 2
            assert all(call.args == ((42,),) for call in lookup.await_args_list)
            assert gate.stats["sql_peak_requests"] == 64
        finally:
            await gate.close()
        lookup.reset_mock()
        gate = pg_gate(lookup)
        pending = asyncio.create_task(check(gate, 42, 0))
        await asyncio.sleep(0)
        await gate.close()
        assert await pending is Decision.CLOSED
        lookup.assert_not_awaited()

    asyncio.run(exercise())


def test_queue_overflow_and_shutdown_deny_pending_and_inflight():
    async def exercise():
        entered, query_cancelled = asyncio.Event(), asyncio.Event()

        async def lookup(ids):
            entered.set()
            try:
                await asyncio.sleep(10)
            finally:
                query_cancelled.set()

        gate = pg_gate(
            lookup, max_users=1, max_requests=1, max_pending=2, max_inflight=1, coalesce=0,
        )
        first = asyncio.create_task(check(gate, 1, 0))
        await asyncio.wait_for(entered.wait(), 1)
        pending = [asyncio.create_task(check(gate, uid, 0)) for uid in (2, 3)]
        await asyncio.sleep(0)
        assert await check(gate, 4, 0) is Decision.OVERFLOW
        await gate.close()
        assert await asyncio.gather(first, *pending) == [Decision.CLOSED] * 3
        assert query_cancelled.is_set() and not gate._pending and not gate._inflight
        assert await check(gate, 1, 0) is Decision.CLOSED

    asyncio.run(exercise())


def test_query_failure_and_timeout_denies_every_awaiter():
    async def exercise():
        async def slow(ids):
            await asyncio.sleep(10)

        gate = pg_gate(slow, coalesce=0, query_timeout=.01)
        try:
            assert await asyncio.gather(check(gate, 1, 0), check(gate, 2, 0)) == [Decision.TIMEOUT] * 2
        finally:
            await gate.close()
        gate = pg_gate(AsyncMock(side_effect=RuntimeError("synthetic private DB error")), coalesce=0)
        try:
            assert await asyncio.gather(check(gate, 1, 0), check(gate, 2, 0)) == [Decision.UNAVAILABLE] * 2
        finally:
            await gate.close()

    asyncio.run(exercise())


def test_batch_sql_is_fresh_indexed_active_human_query():
    from app.services.token_service import active_factor_epochs

    async def exercise():
        with patch("app.core.database.AsyncSessionLocal") as factory:
            db = AsyncMock()
            factory.return_value.__aenter__.return_value = db
            db.execute.side_effect = [
                Mock(all=Mock(return_value=[(42, 1), (43, 0)])),
                Mock(all=Mock(return_value=[(42, 2)])),
            ]
            assert await active_factor_epochs((42, 43)) == {42: 1, 43: 0}
            assert await active_factor_epochs((42, 43)) == {42: 2}
            assert db.execute.await_count == 2
            statement, params = db.execute.await_args.args
            query = str(statement)
            assert "users.id = ANY" in query and "users.factor_session_epoch" in query
            assert "users.is_active" in query and "users.is_bot_mfa" in query
            assert params == {"uids": [42, 43]}

    asyncio.run(exercise())


def test_sealed_redis_session_values_match_direct_authority():
    from app.services.session_store import refresh_key, version_key
    from app.services.token_service import active_egress_sessions, session_active

    async def exercise():
        pairs = ((1, "a"), (1, "b"), (2, "c"), (3, "d"), (4, "e"), (5, "f"))
        stored = {
            refresh_key(1, "a"): "7", refresh_key(1, "b"): "6", version_key(1): "7",
            refresh_key(2, "c"): "1",  # missing generation: legacy default
            refresh_key(3, "d"): "1", version_key(3): "",  # same existing falsy fallback
            refresh_key(4, "e"): None, version_key(4): "1",  # expired / absent
            refresh_key(5, "f"): "1", version_key(5): "8",  # stale
        }

        async def mget(*keys):
            if len(keys) == 1:
                keys = tuple(keys[0])
            return [stored.get(key) for key in keys]

        redis = Mock(mget=AsyncMock(side_effect=mget))
        expected = {pair for pair in pairs if await session_active(redis, *pair)}
        assert expected == {(1, "a"), (2, "c"), (3, "d")}
        redis.mget.reset_mock()
        assert await active_egress_sessions(redis, pairs + ((1, "a"),)) == expected
        redis.mget.assert_awaited_once()
        assert len(redis.mget.await_args.args[0]) == 2 * len(pairs)
        # Malformed response, or decode_responses unexpectedly bypassed,
        # fails the entire operation closed, never infers a successful SID.
        for malformed in (None, ["7"], ["7", "7", "extra"], [b"7", b"7"]):
            redis.mget.side_effect = None
            redis.mget.return_value = malformed
            with pytest.raises(RuntimeError, match="Invalid session authority"):
                await active_egress_sessions(redis, ((1, "a"),))

    asyncio.run(exercise())


def test_redis_stale_sibling_is_not_approved_by_matching_uid_epoch():
    async def exercise():
        sessions = AsyncMock(return_value={(42, "live")})
        pg = AsyncMock(return_value={42: 2})
        gate = FactorEpochBatcher(pg, redis_lookup=sessions, coalesce=0)
        try:
            answers = await asyncio.gather(
                gate.check(42, "stale", 2), gate.check(42, "live", 1),
                gate.check(42, "live", 2), gate.check(99, "expired", 0),
            )
            assert answers == [Decision.REDIS_DENIED, Decision.DENIED, Decision.ALLOWED, Decision.REDIS_DENIED]
            sessions.assert_awaited_once_with(((42, "stale"), (42, "live"), (99, "expired")))
            pg.assert_awaited_once_with((42,))
            assert gate.stats["redis_pairs"] == 3 and gate.stats["redis_requests"] == 4
            assert gate.stats["db_checks"] == 2
            # Every new frame requires new Redis authority even when PG
            # would still authorize that UID/epoch.
            sessions.return_value = set()
            assert await gate.check(42, "live", 2) is Decision.REDIS_DENIED
            assert pg.await_count == 1
        finally:
            await gate.close()

    asyncio.run(exercise())


def test_redis_inflight_membership_is_sealed_before_revocation():
    async def exercise():
        entered, release = asyncio.Event(), asyncio.Event()
        allowed = {(42, "live")}
        reads = []

        async def sessions(pairs):
            snapshot = allowed.intersection(pairs)
            reads.append((pairs, snapshot))
            if len(reads) == 1:
                entered.set()
                await release.wait()
            return snapshot

        pg = AsyncMock(return_value={42: 0})
        gate = FactorEpochBatcher(pg, redis_lookup=sessions, coalesce=0)
        first = asyncio.create_task(gate.check(42, "live", 0))
        try:
            await asyncio.wait_for(entered.wait(), 1)
            allowed.clear()
            assert await asyncio.wait_for(gate.check(42, "live", 0), 1) is Decision.REDIS_DENIED
            assert len(reads) == 2 and not first.done()
            pg.assert_not_awaited()
            release.set()
            # Earlier requests may complete at their existing Redis read
            # boundary; later ones must never borrow that approval.
            assert await first is Decision.ALLOWED
            pg.assert_awaited_once_with((42,))
        finally:
            release.set()
            await gate.close()

    asyncio.run(exercise())


def test_redis_failure_timeout_malformed_and_cancel_before_pg_fail_closed():
    async def exercise():
        pg = AsyncMock(return_value={1: 0, 2: 0})

        async def slow(pairs):
            await asyncio.sleep(10)

        for sessions, expected in (
            (slow, Decision.TIMEOUT),
            (AsyncMock(side_effect=RuntimeError("private")), Decision.UNAVAILABLE),
            (AsyncMock(return_value={(99, "not-requested")}), Decision.UNAVAILABLE),
        ):
            gate = FactorEpochBatcher(pg, redis_lookup=sessions, coalesce=0, redis_timeout=.01)
            try:
                assert await asyncio.gather(gate.check(1, "one", 0), gate.check(2, "two", 0)) == [expected] * 2
                pg.assert_not_awaited()
            finally:
                await gate.close()

        entered, release = asyncio.Event(), asyncio.Event()

        async def sessions(pairs):
            entered.set()
            await release.wait()
            return set(pairs)

        gate = FactorEpochBatcher(pg, redis_lookup=sessions, coalesce=0)
        first = asyncio.create_task(gate.check(1, "one", 0))
        second = asyncio.create_task(gate.check(2, "two", 0))
        try:
            await asyncio.wait_for(entered.wait(), 1)
            first.cancel()
            with pytest.raises(asyncio.CancelledError):
                await first
            release.set()
            assert await second is Decision.ALLOWED
            pg.assert_awaited_once_with((2,))
            assert first.cancelled()
        finally:
            release.set()
            await gate.close()

    asyncio.run(exercise())


def test_total_queue_deadline_and_shutdown_while_redis_inflight():
    async def exercise():
        entered, release = asyncio.Event(), asyncio.Event()
        redis_reads = []

        async def sessions(pairs):
            redis_reads.append(pairs)
            entered.set()
            await release.wait()
            return set(pairs)

        pg = AsyncMock(return_value={1: 0})
        gate = FactorEpochBatcher(pg, redis_lookup=sessions, coalesce=0, max_inflight=1)
        first = asyncio.create_task(gate.check(1, "one", 0))
        try:
            await asyncio.wait_for(entered.wait(), 1)
            with pytest.raises(TimeoutError):
                await asyncio.wait_for(gate.check(2, "queued", 0), .01)
            queued = asyncio.create_task(gate.check(3, "next", 0))
            await asyncio.sleep(0)
            await gate.close()
            assert await first is Decision.CLOSED and await queued is Decision.CLOSED
            assert redis_reads == [((1, "one"),)]
            pg.assert_not_awaited()
            assert not gate._inflight and not gate._pending
        finally:
            release.set()
            await gate.close()

    asyncio.run(exercise())


@pytest.mark.parametrize("uid,sid,epoch", [
    (True, "sid", 0), (0, "sid", 0), (1, "", 0), (1, "a:b", 0),
    (1, None, 0), (1, "x" * 129, 0), (1, "sid", True),
    (1, "sid", -1), (1, "sid", 2**63),
])
def test_malformed_writer_claim_does_not_read_authority(uid, sid, epoch):
    async def exercise():
        sessions, pg = AsyncMock(), AsyncMock()
        gate = FactorEpochBatcher(pg, redis_lookup=sessions)
        try:
            assert await gate.check(uid, sid, epoch) in (Decision.REDIS_DENIED, Decision.DENIED)
            sessions.assert_not_awaited()
            pg.assert_not_awaited()
        finally:
            await gate.close()

    asyncio.run(exercise())
