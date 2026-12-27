"""Fresh, bounded Redis + PostgreSQL authorization at socket writer egress.

Seal request membership BEFORE either dependency read. Each exact SID is
checked against one atomic Redis MGET, then only Redis-approved requests
receive a fresh durable factor read. Later arrivals never join a running
operation, no positive cache/TTL, no producer-side authorization. Confined
to this worker event loop; no DB row lock or socket IO in this class.
"""
from __future__ import annotations

import asyncio
from collections import Counter, deque
from dataclasses import dataclass
from enum import StrEnum
from typing import Awaitable, Callable


_MAX_USERS = 32
_MAX_REQUESTS = 64
_MAX_PENDING = 256
_MAX_INFLIGHT = 3
_COALESCE_SECONDS = .001
_QUERY_TIMEOUT = 2.
Lookup = Callable[[tuple[int, ...]], Awaitable[dict[int, int]]]
SessionLookup = Callable[[tuple[tuple[int, str], ...]], Awaitable[set[tuple[int, str]]]]


class Decision(StrEnum):
    ALLOWED = "allowed"
    DENIED = "epoch_denied"
    REDIS_DENIED = "redis_denied"
    TIMEOUT = "timeout"
    UNAVAILABLE = "unavailable"
    OVERFLOW = "overflow"
    CLOSED = "closed"


@dataclass(slots=True)
class _Request:
    uid: int
    sid: str
    epoch: int
    result: asyncio.Future[Decision]


async def _lookup_sessions(pairs: tuple[tuple[int, str], ...]) -> set[tuple[int, str]]:
    from app.core.redis_client import get_redis
    from app.services.token_service import active_egress_sessions

    return await active_egress_sessions(get_redis(), pairs)


async def _lookup_active(ids: tuple[int, ...]) -> dict[int, int]:
    from app.services.token_service import active_factor_epochs

    return await active_factor_epochs(ids)


class FactorEpochBatcher:
    def __init__(
        self, lookup: Lookup = _lookup_active, *, redis_lookup: SessionLookup = _lookup_sessions,
        max_users: int = _MAX_USERS,
        max_requests: int = _MAX_REQUESTS, max_pending: int = _MAX_PENDING,
        max_inflight: int = _MAX_INFLIGHT, coalesce: float = _COALESCE_SECONDS,
        query_timeout: float = _QUERY_TIMEOUT, redis_timeout: float = _QUERY_TIMEOUT,
    ) -> None:
        # Production uses fixed caps; tests may narrow them for determinism.
        if not (1 <= max_users <= _MAX_USERS and max_users <= max_requests <= _MAX_REQUESTS
                and 1 <= max_pending <= _MAX_PENDING and 1 <= max_inflight <= _MAX_INFLIGHT
                and 0 <= coalesce <= _COALESCE_SECONDS and 0 < query_timeout <= _QUERY_TIMEOUT
                and 0 < redis_timeout <= _QUERY_TIMEOUT):
            raise ValueError("Invalid factor authorization batch limits")
        self._lookup = lookup
        self._redis_lookup = redis_lookup
        self._redis_timeout = redis_timeout
        self._redis_inflight = 0
        self._sql_inflight = 0
        self._max_users = max_users
        self._max_requests = max_requests
        self._max_pending = max_pending
        self._max_inflight = max_inflight
        self._coalesce = coalesce
        self._query_timeout = query_timeout
        self._pending: deque[_Request] = deque()
        self._inflight: dict[asyncio.Task, tuple[_Request, ...]] = {}
        self._scheduled: asyncio.TimerHandle | None = None
        self.closed = False
        # Aggregates only: no user identifiers/claims, session information, or payloads.
        self.stats: Counter[str] = Counter()

    async def check(self, uid: int, sid: str, expected_epoch: int) -> Decision:
        if self.closed:
            return Decision.CLOSED
        # Mirror the already authenticated WS handshake's bounds; retain
        # legacy nonempty SIDs, rather than newly requiring UUID syntax.
        if (type(uid) is not int or not 1 <= uid <= 2147483647
                or not isinstance(sid, str) or not sid or len(sid) > 128 or ":" in sid):
            return Decision.REDIS_DENIED
        if type(expected_epoch) is not int or not 0 <= expected_epoch <= 2**63 - 1:
            return Decision.DENIED
        if len(self._pending) >= self._max_pending:
            return Decision.OVERFLOW
        result = asyncio.get_running_loop().create_future()
        self._pending.append(_Request(uid, sid, expected_epoch, result))
        self.stats["queue_peak"] = max(self.stats["queue_peak"], len(self._pending))
        self._schedule()
        # Await directly: external timeout/cancellation cancels this exact
        # future. The query may continue for other awaiters, never for a
        # subsequent frame; completing a cancelled future is forbidden.
        return await result

    def _schedule(self) -> None:
        if (self.closed or self._scheduled is not None or not self._pending
                or len(self._inflight) >= self._max_inflight):
            return
        self._scheduled = asyncio.get_running_loop().call_later(self._coalesce, self._dispatch)

    def _dispatch(self) -> None:
        self._scheduled = None
        if self.closed:
            return
        while self._pending and len(self._inflight) < self._max_inflight:
            requests: list[_Request] = []
            users: set[int] = set()
            while self._pending and len(requests) < self._max_requests:
                request = self._pending[0]
                if request.result.done():
                    self._pending.popleft()
                    continue
                if request.uid not in users and len(users) >= self._max_users:
                    break
                self._pending.popleft()
                requests.append(request)
                users.add(request.uid)
            if not requests:
                continue
            # Seal membership synchronously BEFORE Redis or PG starts. A
            # later frame must create a new batch, even for the same SID.
            batch = tuple(requests)
            task = asyncio.create_task(self._run_batch(batch))
            self._inflight[task] = batch
            task.add_done_callback(self._finished)
            self.stats["auth_inflight_peak"] = max(self.stats["auth_inflight_peak"], len(self._inflight))

    @staticmethod
    def _resolve(request: _Request, decision: Decision) -> None:
        if not request.result.done():
            request.result.set_result(decision)

    async def _run_batch(self, batch: tuple[_Request, ...]) -> None:
        live = tuple(request for request in batch if not request.result.done())
        if not live:
            return
        pairs = tuple(dict.fromkeys((request.uid, request.sid) for request in live))
        self.stats["redis_batches"] += 1
        self.stats["redis_pairs"] += len(pairs)
        self.stats["redis_requests"] += len(live)
        self.stats["redis_peak_pairs"] = max(self.stats["redis_peak_pairs"], len(pairs))
        self._redis_inflight += 1
        self.stats["redis_inflight_peak"] = max(self.stats["redis_inflight_peak"], self._redis_inflight)
        try:
            async with asyncio.timeout(self._redis_timeout):
                active = await self._redis_lookup(pairs)
            if not isinstance(active, set) or not active.issubset(pairs):
                raise RuntimeError("Invalid sealed session authority result")
        except TimeoutError:
            self.stats["redis_batch_timeout"] += 1
            for request in live:
                self._resolve(request, Decision.TIMEOUT)
            return
        except asyncio.CancelledError:
            for request in live:
                self._resolve(request, Decision.CLOSED)
            raise
        except Exception:
            self.stats["redis_batch_unavailable"] += 1
            for request in live:
                self._resolve(request, Decision.UNAVAILABLE)
            return
        finally:
            self._redis_inflight -= 1

        # Do not expose a failed Redis SID to PG, even if another SID for the
        # same UID is valid. Cancellation between dependency reads excludes
        # that exact requester; no newly arriving request can be appended.
        approved: list[_Request] = []
        for request in live:
            if request.result.done():
                continue
            if (request.uid, request.sid) not in active:
                self._resolve(request, Decision.REDIS_DENIED)
            elif self.closed:
                self._resolve(request, Decision.CLOSED)
            else:
                approved.append(request)
        if not approved:
            return
        ids = tuple(dict.fromkeys(request.uid for request in approved))
        self.stats["db_checks"] += len(approved)
        self.stats["sql_batches"] += 1
        self.stats["sql_users"] += len(ids)
        self.stats["sql_requests"] += len(approved)
        self.stats["sql_peak_users"] = max(self.stats["sql_peak_users"], len(ids))
        self.stats["sql_peak_requests"] = max(self.stats["sql_peak_requests"], len(approved))
        self._sql_inflight += 1
        self.stats["sql_inflight_peak"] = max(self.stats["sql_inflight_peak"], self._sql_inflight)
        try:
            async with asyncio.timeout(self._query_timeout):
                epochs = await self._lookup(ids)
        except TimeoutError:
            self.stats["sql_batch_timeout"] += 1
            for request in approved:
                self._resolve(request, Decision.TIMEOUT)
        except asyncio.CancelledError:
            for request in approved:
                self._resolve(request, Decision.CLOSED)
            raise
        except Exception:
            self.stats["sql_batch_unavailable"] += 1
            for request in approved:
                self._resolve(request, Decision.UNAVAILABLE)
        else:
            for request in approved:
                current = epochs.get(request.uid)
                allowed = current is not None and current == request.epoch
                decision = Decision.ALLOWED if allowed else Decision.DENIED
                # close() resolves and cancels before any late result can
                # reach a writer; an already cancelled waiter is untouched.
                self._resolve(request, Decision.CLOSED if self.closed else decision)
        finally:
            self._sql_inflight -= 1

    def _finished(self, task: asyncio.Task) -> None:
        batch = self._inflight.pop(task, ())
        # Covers catastrophic cancellation before the coroutine even ran,
        # or an unexpected exception while mapping a result. Fail closed, no
        # unobserved background task exception or stuck waiter.
        if task.cancelled():
            for request in batch:
                self._resolve(request, Decision.CLOSED)
        elif task.exception() is not None:
            for request in batch:
                self._resolve(request, Decision.UNAVAILABLE)
        self._schedule()

    async def close(self) -> None:
        """Deny and drain all unsent authorizations, then end dependency tasks."""
        self.closed = True
        if self._scheduled is not None:
            self._scheduled.cancel()
            self._scheduled = None
        while self._pending:
            self._resolve(self._pending.popleft(), Decision.CLOSED)
        tasks = tuple(self._inflight)
        for task, batch in tuple(self._inflight.items()):
            # A task cancelled before its coroutine starts cannot resolve
            # its batch on its own. Deny these exact futures here first.
            for request in batch:
                self._resolve(request, Decision.CLOSED)
            task.cancel()
        if tasks:
            await asyncio.gather(*tasks, return_exceptions=True)
