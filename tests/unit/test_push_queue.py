"""Offline-only bounded durable queue mechanics; injected provider, no egress."""
import asyncio
from contextlib import asynccontextmanager
from datetime import timedelta
from types import SimpleNamespace
from unittest.mock import AsyncMock
from uuid import uuid4

import pytest
from sqlalchemy.dialects import postgresql

from app.core.config import settings
from app.crypto.push import encrypt_subscription
from app.models.chat import ChatType
from app.services.push_delivery_policy import DeliveryResult, GENERIC_PAYLOAD
from app.services.push_queue import (
    FRESH_WINDOW, MAX_QUEUE_ROWS, PushClaim, claim_next, claim_query,
    enqueue_push, enqueue_push_if_enabled, process_one, queue_enabled, transition,
)
from tests.unit.test_push_enrollment import NOW, enrollment, public_key


def enable(monkeypatch):
    monkeypatch.setattr(settings, "WEB_PUSH_ENROLLMENT_ENABLED", True)
    monkeypatch.setattr(settings, "WEB_PUSH_QUEUE_ENABLED", True)
    monkeypatch.setattr(settings, "WEB_PUSH_PUBLIC_KEY", public_key())
    monkeypatch.setattr(settings, "WEB_PUSH_PROVIDER_HOSTS", "fcm.googleapis.com")


def test_queue_off_is_zero_database_work(monkeypatch):
    monkeypatch.setattr(settings, "WEB_PUSH_QUEUE_ENABLED", False)
    db = SimpleNamespace(scalar=AsyncMock(), execute=AsyncMock())
    assert not queue_enabled()
    assert asyncio.run(enqueue_push(db, 100, NOW)) == 0
    asyncio.run(enqueue_push_if_enabled(db, 100))
    db.scalar.assert_not_awaited()
    db.execute.assert_not_awaited()


def test_enqueue_capacity_and_id_only_deduplication(monkeypatch):
    enable(monkeypatch)
    assert queue_enabled()
    for values in ([False], [True, MAX_QUEUE_ROWS]):
        db = SimpleNamespace(scalar=AsyncMock(side_effect=values), execute=AsyncMock())
        assert asyncio.run(enqueue_push(db, 100, NOW)) == 0
        db.execute.assert_not_awaited()
    device = uuid4()
    db = SimpleNamespace(
        scalar=AsyncMock(side_effect=[True, MAX_QUEUE_ROWS-1]),
        execute=AsyncMock(side_effect=[SimpleNamespace(all=lambda:[(device,3)]), SimpleNamespace(all=lambda:[(1,)])]),
    )
    assert asyncio.run(enqueue_push(db,100,NOW)) == 1
    query = db.execute.await_args_list[0].args[0]
    sql = str(query.compile(dialect=postgresql.dialect()))
    assert "content_encrypted" not in sql and "subscription_cipher" not in sql
    assert "user_blocks" in sql and "group_mention_recipients" in sql and "thread_follows" in sql
    insert = db.execute.await_args_list[1].args[0].compile(dialect=postgresql.dialect())
    assert "ON CONFLICT (subscription_id, message_id) DO NOTHING" in str(insert)
    assert insert.params["subscription_id_m0"] == device and insert.params["subscription_generation_m0"] == 3
    assert insert.params["message_id_m0"] == 100
    assert not any("content" in key or "payload" in key for key in insert.params)
    # Duplicate insert returns no row; no second notification work admitted.
    db.scalar = AsyncMock(side_effect=[True, 1])
    db.execute = AsyncMock(side_effect=[SimpleNamespace(all=lambda:[(device,3)]),SimpleNamespace(all=lambda:[])])
    assert asyncio.run(enqueue_push(db,100,NOW)) == 0


def test_claim_lease_skip_locked_and_bounded_retry(monkeypatch):
    enable(monkeypatch)
    row = SimpleNamespace(id=1,message_id=2,subscription_id=uuid4(),subscription_generation=4,
                          state="pending",attempts=0,created_at=NOW)
    db = SimpleNamespace(scalar=AsyncMock(return_value=row),commit=AsyncMock())
    claim = asyncio.run(claim_next(db,NOW))
    assert claim.attempt == 1 and row.state == "sending" and row.next_attempt_at > NOW
    sql = str(claim_query(NOW).compile(dialect=postgresql.dialect()))
    assert "FOR UPDATE SKIP LOCKED" in sql
    assert transition(claim,DeliveryResult.RETRY,NOW) == ("pending",NOW+timedelta(seconds=15))
    final = PushClaim(1,2,row.subscription_id,4,3,NOW)
    assert transition(final,DeliveryResult.RETRY,NOW) == ("failed",NOW)
    assert transition(claim,DeliveryResult.RETRY,NOW+FRESH_WINDOW) == ("failed",NOW+FRESH_WINDOW)
    assert transition(claim,DeliveryResult.DELIVERED,NOW) == ("delivered",NOW)
    assert transition(claim,DeliveryResult.REVOKE,NOW) == ("cancelled",NOW)


def session_factory(*sessions):
    queue=iter(sessions)
    @asynccontextmanager
    async def factory():
        yield next(queue)
    return factory


def synthetic_job():
    data = enrollment().model_dump(mode="json")
    device = uuid4()
    row = SimpleNamespace(id=5,message_id=11,subscription_id=device,subscription_generation=4,
                          state="pending",attempts=0,created_at=NOW)
    sub = SimpleNamespace(id=device,user_id=17,session_id="active-session",expires_at=NOW+timedelta(days=1),
                          subscription_cipher=encrypt_subscription(17,device,data),generation=4)
    candidate = (sub,"all",None,None,None,None,False,None,None,None,ChatType.group,None,None,False,False)
    return row,candidate,data


@pytest.mark.parametrize("scenario,result,state",[
    ("success",DeliveryResult.DELIVERED,"delivered"),
    ("retry",DeliveryResult.RETRY,"pending"),
    ("gone",DeliveryResult.REVOKE,"cancelled"),
    ("muted",DeliveryResult.SUPPRESSED,"cancelled"),
    ("revoked_session",DeliveryResult.SUPPRESSED,"cancelled"),
    ("renewed_subscription",DeliveryResult.SUPPRESSED,"cancelled"),
])
def test_claim_load_fresh_policy_mock_delivery_and_cas(monkeypatch,scenario,result,state):
    enable(monkeypatch)
    row,candidate,data = synthetic_job()
    first=SimpleNamespace(scalar=AsyncMock(return_value=row),commit=AsyncMock())
    if scenario=="muted":
        candidate=(*candidate[:6],True,*candidate[7:])
    last=SimpleNamespace(execute=AsyncMock(),commit=AsyncMock())
    second=SimpleNamespace(execute=AsyncMock(return_value=SimpleNamespace(
        one_or_none=lambda:None if scenario=="renewed_subscription" else candidate)))
    provider=SimpleNamespace(send=AsyncMock(return_value={"retry":429,"gone":410}.get(scenario,201)))
    session=AsyncMock(return_value=scenario!="revoked_session")
    actual=asyncio.run(process_one(session_factory(first,second,last),provider,session,now=NOW))
    assert actual==result
    first.commit.assert_awaited_once()
    last.commit.assert_awaited_once()
    if scenario in ("success","retry","gone"):
        provider.send.assert_awaited_once_with(data,GENERIC_PAYLOAD)
    else:
        provider.send.assert_not_awaited()
    select_sql=str(second.execute.call_args.args[0].compile(dialect=postgresql.dialect()))
    assert "push_subscriptions.generation" in select_sql and "push_deliveries.attempts" in select_sql
    update_stmt=last.execute.await_args_list[-1].args[0].compile()
    assert update_stmt.params["state"]==state and update_stmt.params["attempts_1"]==1
    if scenario=="gone":
        delete_stmt=last.execute.await_args_list[0].args[0].compile()
        assert delete_stmt.params["generation_1"]==4 and delete_stmt.params["id_1"]==row.subscription_id
    else:
        assert last.execute.await_count==1


def test_optional_enqueue_savepoint_failure_does_not_break_message(monkeypatch):
    from sqlalchemy.exc import SQLAlchemyError
    enable(monkeypatch)
    events=[]
    @asynccontextmanager
    async def savepoint():
        events.append("enter")
        try:
            yield
        except SQLAlchemyError:
            events.append("rollback")
            raise
    db=SimpleNamespace(begin_nested=savepoint,scalar=AsyncMock(side_effect=SQLAlchemyError("synthetic")),execute=AsyncMock())
    asyncio.run(enqueue_push_if_enabled(db,100))
    assert events==["enter","rollback"]
    db.execute.assert_not_awaited()
