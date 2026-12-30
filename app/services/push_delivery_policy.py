"""Pure notification policy, and a single bounded mockable provider attempt.

There is deliberately no queue, event hook, task loop or concrete network
transport. A future adapter must derive all context from fresh server-side
authorization state, never from a client request.
"""
import asyncio
from dataclasses import dataclass
from datetime import datetime
from enum import StrEnum
from typing import Protocol
from zoneinfo import ZoneInfo, ZoneInfoNotFoundError

MAX_ATTEMPTS = 3
GENERIC_PAYLOAD = b'{"type":"messenger_push_v1"}'


@dataclass(frozen=True)
class PushContext:
    authorized: bool
    session_active: bool
    recipient_active: bool
    blocked: bool
    from_self: bool
    chat_muted: bool | None
    account_level: str | None
    mentioned: bool
    direct: bool
    thread_allowed: bool
    expires_at: datetime
    dnd_until: datetime | None = None
    dnd_start: int | None = None
    dnd_end: int | None = None
    dnd_timezone: str | None = None


def quiet_now(context: PushContext, now: datetime) -> bool:
    if context.dnd_until is not None and context.dnd_until > now:
        return True
    start, end, zone = context.dnd_start, context.dnd_end, context.dnd_timezone
    if start is None and end is None and zone is None:
        return False
    if start is None or end is None or not zone or not 0 <= start < 1440 or not 0 <= end < 1440 or start == end:
        return True
    try:
        local = now.astimezone(ZoneInfo(zone))
    except (ValueError, ZoneInfoNotFoundError):
        return True
    minute = local.hour * 60 + local.minute
    return start <= minute < end if start < end else minute >= start or minute < end


def should_send(context: PushContext, now: datetime) -> bool:
    if (not context.authorized or not context.session_active or not context.recipient_active
            or context.blocked or context.from_self or not context.thread_allowed
            or context.expires_at <= now or context.chat_muted is True or quiet_now(context, now)):
        return False
    # Unset/unknown server preference is conservative: no background send.
    return context.account_level == "all" or (
        context.account_level == "mentions" and (context.mentioned or context.direct)
    )


class DeliveryResult(StrEnum):
    SUPPRESSED = "suppressed"
    DELIVERED = "delivered"
    REVOKE = "revoke"
    RETRY = "retry"
    DISCARDED = "discarded"


class PushProvider(Protocol):
    async def send(self, subscription: dict, payload: bytes) -> int: ...


async def attempt_delivery(provider: PushProvider, subscription: dict, context: PushContext,
                           now: datetime, attempt: int) -> DeliveryResult:
    if not should_send(context, now):
        return DeliveryResult.SUPPRESSED
    if not 1 <= attempt <= MAX_ATTEMPTS:
        return DeliveryResult.DISCARDED
    try:
        status = await asyncio.wait_for(provider.send(subscription, GENERIC_PAYLOAD), timeout=5)
    except (TimeoutError, ConnectionError):
        status = 503
    if 200 <= status < 300:
        return DeliveryResult.DELIVERED
    if status in (404, 410):
        return DeliveryResult.REVOKE
    if status in (408, 429) or 500 <= status < 600:
        return DeliveryResult.RETRY if attempt < MAX_ATTEMPTS else DeliveryResult.DISCARDED
    return DeliveryResult.DISCARDED
