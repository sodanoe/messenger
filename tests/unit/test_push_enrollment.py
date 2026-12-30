"""Offline-only Web Push enrollment and delivery-policy contracts."""
import asyncio
import base64
from dataclasses import replace
from datetime import datetime, timedelta, timezone
from types import SimpleNamespace
from unittest.mock import AsyncMock, Mock
from uuid import uuid4

import pytest
from cryptography.exceptions import InvalidTag
from cryptography.hazmat.primitives import serialization
from cryptography.hazmat.primitives.asymmetric import ec
from fastapi import HTTPException
from pydantic import ValidationError

from app.core.config import settings
from app.core.push_enrollment import allowed_providers, validate_endpoint, validate_public_key
from app.crypto.push import decrypt_subscription, encrypt_subscription, endpoint_digest
from app.schemas.push import PushEnrollment
from app.services.push_delivery_policy import DeliveryResult, GENERIC_PAYLOAD, PushContext, attempt_delivery, should_send
from app.services.push_enrollment import MAX_AGE, PushEnrollmentService, expires_at

NOW = datetime(2026, 12, 30, 12, tzinfo=timezone.utc)
HOSTS = allowed_providers("fcm.googleapis.com")
ENDPOINT = "https://fcm.googleapis.com/fcm/send/synthetic-browser-identifier"


def enc(raw):
    return base64.urlsafe_b64encode(raw).decode().rstrip("=")


def public_key():
    return enc(ec.generate_private_key(ec.SECP256R1()).public_key().public_bytes(
        serialization.Encoding.X962, serialization.PublicFormat.UncompressedPoint,
    ))


def enrollment(**overrides):
    return PushEnrollment.model_validate({"endpoint": ENDPOINT, "keys": {"p256dh": public_key(), "auth": enc(b"a" * 16)}, **overrides})


def test_valid_keys_and_bounded_subscription_endpoint():
    data = enrollment()
    assert validate_endpoint(data.endpoint, HOSTS) == ENDPOINT
    assert validate_public_key(data.keys.p256dh) == data.keys.p256dh
    for invalid in ("https://example.invalid/push/only", "http://fcm.googleapis.com/push", "https://fcm.googleapis.com/", "https://fcm.googleapis.com/push?opaque=1"):
        with pytest.raises(ValueError):
            validate_endpoint(invalid, HOSTS)
    with pytest.raises(ValueError):
        allowed_providers("example.invalid")
    with pytest.raises(ValidationError):
        enrollment(keys={"p256dh": enc(b"\x04" + bytes(64)), "auth": enc(b"a" * 16)})
    with pytest.raises(ValidationError):
        enrollment(expirationTime=True)
    with pytest.raises(ValidationError):
        enrollment(keys={"p256dh": public_key(), "auth": "short"})


def test_ciphertext_owner_bound_and_digest_not_plaintext():
    row_id = uuid4()
    data = enrollment().model_dump()
    cipher = encrypt_subscription(1, row_id, data)
    assert data["endpoint"] not in cipher
    assert decrypt_subscription(1, row_id, cipher) == data
    for actor, ident in ((2, row_id), (1, uuid4())):
        with pytest.raises(InvalidTag):
            decrypt_subscription(actor, ident, cipher)
    assert len(endpoint_digest(ENDPOINT)) == 64
    assert endpoint_digest(ENDPOINT) == endpoint_digest(ENDPOINT)
    assert endpoint_digest(ENDPOINT) != endpoint_digest(ENDPOINT + "-other")


def test_expiration_bounded_and_invalid():
    assert expires_at(enrollment(), NOW) == NOW + MAX_AGE
    assert expires_at(enrollment(expirationTime=int((NOW + timedelta(days=99)).timestamp()*1000)), NOW) == NOW + MAX_AGE
    expected = NOW + timedelta(hours=5)
    assert expires_at(enrollment(expirationTime=int(expected.timestamp()*1000)), NOW) == expected
    with pytest.raises(HTTPException) as exc:
        expires_at(enrollment(expirationTime=int(NOW.timestamp()*1000)), NOW)
    assert exc.value.status_code == 422


def test_default_disabled_no_database_hit(monkeypatch):
    monkeypatch.setattr(settings, "WEB_PUSH_ENROLLMENT_ENABLED", False)
    db = SimpleNamespace(execute=AsyncMock(), scalar=AsyncMock(), commit=AsyncMock())
    with pytest.raises(HTTPException) as exc:
        asyncio.run(PushEnrollmentService(db).register(1, "session", enrollment()))
    assert exc.value.status_code == 503
    db.execute.assert_not_awaited()


def test_enrollment_scoped_and_encrypted(monkeypatch):
    monkeypatch.setattr(settings, "WEB_PUSH_ENROLLMENT_ENABLED", True)
    monkeypatch.setattr(settings, "WEB_PUSH_PUBLIC_KEY", public_key())
    monkeypatch.setattr(settings, "WEB_PUSH_PROVIDER_HOSTS", "fcm.googleapis.com")
    db = SimpleNamespace(execute=AsyncMock(), scalar=AsyncMock(side_effect=[None,0]),
                         commit=AsyncMock(), rollback=AsyncMock(), add=Mock())
    service = PushEnrollmentService(db)
    data = enrollment()
    public = asyncio.run(service.register(17, "opaque-session", data))
    row = db.add.call_args.args[0]
    assert row.user_id == 17 and row.session_id == "opaque-session" and row.id == public.id and row.factor_epoch == 0
    assert decrypt_subscription(17, row.id, row.subscription_cipher) == data.model_dump()
    assert set(public.model_dump()) == {"id", "created_at", "expires_at"}
    db.commit.assert_awaited_once()
    asyncio.run(service.revoke(17, row.id))
    revoke = db.execute.call_args.args[0]
    assert revoke.compile().params == {"user_id_1": 17, "id_1": row.id}


def test_cross_owner_and_quota_rejected_without_write(monkeypatch):
    monkeypatch.setattr(settings, "WEB_PUSH_ENROLLMENT_ENABLED", True)
    monkeypatch.setattr(settings, "WEB_PUSH_PUBLIC_KEY", public_key())
    monkeypatch.setattr(settings, "WEB_PUSH_PROVIDER_HOSTS", "fcm.googleapis.com")
    for result in ([SimpleNamespace(user_id=99)], [None,5]):
        db = SimpleNamespace(execute=AsyncMock(), scalar=AsyncMock(side_effect=result),
                             commit=AsyncMock(), rollback=AsyncMock(), add=Mock())
        with pytest.raises(HTTPException) as exc:
            asyncio.run(PushEnrollmentService(db).register(17, "opaque-session", enrollment()))
        assert exc.value.status_code == 409
        db.add.assert_not_called()
        db.commit.assert_not_awaited()
        db.rollback.assert_awaited_once()


def allowed_context():
    return PushContext(authorized=True, session_active=True, recipient_active=True,
                       blocked=False, from_self=False, chat_muted=False, account_level="all",
                       mentioned=False, direct=False, thread_allowed=True, expires_at=NOW+timedelta(days=1))


def test_delivery_policy_dnd_mentions_membership_and_privacy():
    base = allowed_context()
    assert should_send(base, NOW)
    for changes in ({"authorized":False}, {"session_active":False}, {"recipient_active":False}, {"blocked":True},
                    {"from_self":True}, {"chat_muted":True}, {"account_level":"off"}, {"account_level":None},
                    {"account_level":"mentions"}, {"thread_allowed":False}, {"expires_at":NOW},
                    {"dnd_until":NOW+timedelta(seconds=1)},
                    {"dnd_start":600,"dnd_end":900,"dnd_timezone":"UTC"},
                    {"dnd_start":1200,"dnd_end":780,"dnd_timezone":"UTC"},
                    {"dnd_start":600,"dnd_end":900,"dnd_timezone":"Not/AZone"}):
        assert not should_send(replace(base, **changes), NOW), changes
    assert should_send(replace(base, account_level="mentions", mentioned=True), NOW)
    assert should_send(replace(base, account_level="mentions", direct=True), NOW)
    assert should_send(replace(base, dnd_start=900, dnd_end=600, dnd_timezone="UTC"), NOW)


def test_single_mock_delivery_attempt_is_bounded_and_generic():
    base = allowed_context()
    synthetic = {"opaque": "never sent over network"}
    for status, attempt, expected in ((201,1,DeliveryResult.DELIVERED),(410,1,DeliveryResult.REVOKE),
                                      (429,1,DeliveryResult.RETRY),(503,3,DeliveryResult.DISCARDED),
                                      (400,1,DeliveryResult.DISCARDED),(200,4,DeliveryResult.DISCARDED)):
        provider = SimpleNamespace(send=AsyncMock(return_value=status))
        assert asyncio.run(attempt_delivery(provider, synthetic, base, NOW, attempt)) == expected
        if attempt <= 3:
            provider.send.assert_awaited_once_with(synthetic, GENERIC_PAYLOAD)
        else:
            provider.send.assert_not_awaited()
    provider = SimpleNamespace(send=AsyncMock())
    assert asyncio.run(attempt_delivery(provider, synthetic, replace(base, authorized=False), NOW, 1)) == DeliveryResult.SUPPRESSED
    provider.send.assert_not_awaited()
    assert GENERIC_PAYLOAD == b'{"type":"messenger_push_v1"}'


def test_mock_dispatch_end_to_end_enrollment_membership_session_and_revocation(monkeypatch):
    from app.models.chat import ChatType
    from app.services.push_dispatch import candidate_query, dispatch_for_message

    monkeypatch.setattr(settings, "WEB_PUSH_ENROLLMENT_ENABLED", True)
    monkeypatch.setattr(settings, "WEB_PUSH_PUBLIC_KEY", public_key())
    monkeypatch.setattr(settings, "WEB_PUSH_PROVIDER_HOSTS", "fcm.googleapis.com")
    # Exercise actual encryption/storage service then candidate dispatch
    # without any database/network/provider service credentials.
    db = SimpleNamespace(execute=AsyncMock(), scalar=AsyncMock(side_effect=[None,0]),
                         commit=AsyncMock(), rollback=AsyncMock(), add=Mock())
    data = enrollment()
    asyncio.run(PushEnrollmentService(db).register(17, "opaque-session", data))
    sub = db.add.call_args.args[0]
    sub.expires_at = NOW+timedelta(days=1)
    sub2 = SimpleNamespace(id=uuid4(), user_id=18, session_id="revoked", expires_at=sub.expires_at)
    def row(device, level, muted=False, mentioned=False):
        return (
            device, level, None, None, None, None, muted, None, None, None, ChatType.group, None, None, mentioned, False,
        )
    provider = SimpleNamespace(send=AsyncMock(return_value=410))
    session = AsyncMock(side_effect=lambda uid,sid:sid=="opaque-session")
    db.commit.reset_mock()
    db.execute = AsyncMock(side_effect=[SimpleNamespace(all=lambda:[row(sub,"all"),row(sub2,"all")]),None])
    result = asyncio.run(dispatch_for_message(db,provider,77,session,now=NOW))
    assert result == {sub.id:DeliveryResult.REVOKE,sub2.id:DeliveryResult.SUPPRESSED}
    provider.send.assert_awaited_once_with(data.model_dump(mode="json"), GENERIC_PAYLOAD)
    db.commit.assert_awaited_once()
    deletion = db.execute.call_args.args[0].compile().params
    assert deletion["id_1"] == sub.id and deletion["user_id_1"] == 17 and deletion["session_id_1"] == "opaque-session" and deletion["factor_epoch_1"] == 0
    sql = str(candidate_query(77,NOW))
    assert "content_encrypted" not in sql and "chat_members" in sql and "user_blocks" in sql and "thread_follows" in sql
    # Flag OFF produces no selection and no call.
    monkeypatch.setattr(settings, "WEB_PUSH_ENROLLMENT_ENABLED", False)
    db.execute.reset_mock()
    provider.send.reset_mock()
    assert asyncio.run(dispatch_for_message(db,provider,77,session,now=NOW)) == {}
    db.execute.assert_not_awaited()
    provider.send.assert_not_awaited()
