"""Disposable PostgreSQL/Redis integration only; synthetic provider, no egress."""
import asyncio
import base64
import os
from types import SimpleNamespace
from unittest.mock import AsyncMock
from uuid import uuid4

import pytest
from cryptography.hazmat.primitives import serialization
from cryptography.hazmat.primitives.asymmetric import ec

from tests.local.guard import require_local_qa
from tests.support.api import auth


def _b64(raw):
    return base64.urlsafe_b64encode(raw).decode().rstrip("=")


@pytest.mark.skipif(os.environ.get("MESSENGER_LOCAL_QA") != "1", reason="Requires guarded disposable local database")
def test_real_message_transaction_mock_push_outbox(client, make_user, monkeypatch):
    require_local_qa(os.environ)
    from sqlalchemy import select, update
    from app.core.config import settings
    from app.core.database import AsyncSessionLocal, engine
    from app.core.jwt import decode_access_token_with_epoch
    from app.core.redis_client import close_redis, get_redis
    from app.models.chat import ChatMember
    from app.models.push_delivery import PushDelivery
    from app.models.push_subscription import PushSubscription
    from app.schemas.push import PushEnrollment
    from app.services.message_service import MessageService
    from app.services.push_delivery_policy import DeliveryResult, GENERIC_PAYLOAD
    from app.services.push_enrollment import PushEnrollmentService
    from app.services.push_queue import process_one
    from app.services.token_service import session_active

    sender, recipient = make_user(), make_user()
    chat = client.post("/chats/group", headers=auth(sender), json={
        "name":"Push queue synthetic", "member_ids":[recipient["id"]],
    }).raise_for_status().json()["id"]
    client.patch("/users/me/notifications", headers=auth(recipient), json={"level":"all"}).raise_for_status()
    # HTTP application still runs OFF; only this local test process enables
    # candidate enrollment/queue against the guarded disposable schema.
    assert client.get("/push/subscriptions", headers=auth(recipient)).raise_for_status().json()["delivery_available"] is False
    synthetic_key = _b64(ec.generate_private_key(ec.SECP256R1()).public_key().public_bytes(
        serialization.Encoding.X962, serialization.PublicFormat.UncompressedPoint,
    ))
    monkeypatch.setattr(settings, "WEB_PUSH_ENROLLMENT_ENABLED", True)
    monkeypatch.setattr(settings, "WEB_PUSH_QUEUE_ENABLED", True)
    monkeypatch.setattr(settings, "WEB_PUSH_PUBLIC_KEY", synthetic_key)
    monkeypatch.setattr(settings, "WEB_PUSH_PROVIDER_HOSTS", "fcm.googleapis.com")
    subscription = PushEnrollment(endpoint="https://fcm.googleapis.com/fcm/send/qa-"+uuid4().hex,
                                  keys={"p256dh":synthetic_key, "auth":_b64(bytes(16))})
    _, sid, epoch = decode_access_token_with_epoch(recipient["token"])

    async def active(user_id, session_id):
        return await session_active(get_redis(), user_id, session_id)

    async def exercise():
        try:
            async with AsyncSessionLocal() as db:
                record = await PushEnrollmentService(db).register(recipient["id"], sid, subscription, epoch)

            async def send(key=None):
                async with AsyncSessionLocal() as db:
                    return await MessageService(db).send_message(chat,sender["id"],"synthetic generic notification",client_id=key)

            async def queue_for(message_id):
                async with AsyncSessionLocal() as db:
                    rows = await db.scalars(select(PushDelivery).where(PushDelivery.message_id==message_id))
                    return [(row.state,row.attempts,row.subscription_id) for row in rows]

            async def mute(value):
                async with AsyncSessionLocal() as db:
                    await db.execute(update(ChatMember).where(ChatMember.chat_id==chat,ChatMember.user_id==recipient["id"]).values(notifications_muted=value))
                    await db.commit()

            key=uuid4()
            message=await send(key)
            assert (await send(key))["id"]==message["id"]
            assert await queue_for(message["id"])==[("pending",0,record.id)]
            await mute(True)  # Preference changed after enqueue; actual delivery must recheck.
            provider=SimpleNamespace(send=AsyncMock(return_value=201))
            assert await process_one(AsyncSessionLocal,provider,active)==DeliveryResult.SUPPRESSED
            provider.send.assert_not_awaited()
            assert await queue_for(message["id"])==[("cancelled",1,record.id)]

            await mute(False)
            message=await send()
            assert await process_one(AsyncSessionLocal,provider,active)==DeliveryResult.DELIVERED
            provider.send.assert_awaited_once_with(subscription.model_dump(mode="json"),GENERIC_PAYLOAD)
            assert await queue_for(message["id"])==[("delivered",1,record.id)]

            provider.send.return_value=410
            message=await send()
            assert await process_one(AsyncSessionLocal,provider,active)==DeliveryResult.REVOKE
            async with AsyncSessionLocal() as db:
                assert await db.get(PushSubscription,record.id) is None
            assert await queue_for(message["id"])==[]  # cascade revocation

            message=await send()
            assert await queue_for(message["id"])==[]
        finally:
            await close_redis()
            await engine.dispose()
    asyncio.run(exercise())
