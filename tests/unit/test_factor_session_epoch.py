"""Durable revocation checks, offline; Redis success alone is insufficient."""
import asyncio
from types import SimpleNamespace
from unittest.mock import AsyncMock, Mock, patch

import jwt
import pytest
from fastapi import HTTPException, Response
from starlette.websockets import WebSocketState


def test_signed_factor_epoch_and_legacy_zero(monkeypatch):
    from app.core.config import settings
    from app.core.jwt import (ALGORITHM, JWTError, create_access_token,
                              create_refresh_token, decode_access_token_with_epoch,
                              decode_refresh_token_with_epoch)

    legacy = {"sub": "42", "sid": "synthetic", "type": "access", "exp": 4102444800}
    assert decode_access_token_with_epoch(jwt.encode(legacy, settings.JWT_SECRET, algorithm=ALGORITHM)) == (42, "synthetic", 0)
    for invalid in (None, True, -1, "1", 1.0, 2**63):
        with pytest.raises(JWTError):
            decode_access_token_with_epoch(jwt.encode(legacy | {"factor_epoch": invalid}, settings.JWT_SECRET, algorithm=ALGORITHM))
    assert decode_access_token_with_epoch(create_access_token(42, "synthetic", 9)) == (42, "synthetic", 9)
    uid, sid, epoch = decode_refresh_token_with_epoch(create_refresh_token(42, 9))
    assert uid == 42 and sid and epoch == 9


def test_refresh_preserves_signed_epoch_and_router_denies_old_epoch():
    from app.core.jwt import create_refresh_token, decode_access_token_with_epoch
    from app.routers.auth import refresh_token
    from app.services.token_service import TokenService

    async def exercise():
        old = create_refresh_token(42, 1)
        user = SimpleNamespace(id=42, is_active=True, is_bot=False, factor_session_epoch=2)
        with (patch("app.services.token_service.SessionStore") as store,
              patch("app.routers.auth.get_redis"),
              patch("app.routers.auth.UserRepository") as repo):
            store.return_value.touch = AsyncMock(return_value=True)
            repo.return_value.get_by_id = AsyncMock(return_value=user)
            minted = await TokenService().refresh(old, Mock())
            assert decode_access_token_with_epoch(minted)[2] == 1
            request = SimpleNamespace(headers={})
            with pytest.raises(HTTPException) as error:
                await refresh_token(request, Response(), old, Mock())
            assert error.value.status_code == 401
            valid = create_refresh_token(42, 2)
            result = await refresh_token(request, Response(), valid, Mock())
            assert decode_access_token_with_epoch(result["access_token"])[2] == 2

    asyncio.run(exercise())


def test_http_legacy_epoch_only_valid_at_zero():
    from app.core.deps import get_current_user
    from app.core.jwt import create_access_token, ALGORITHM
    from app.core.config import settings

    async def exercise():
        user = SimpleNamespace(id=42, is_active=True, is_bot=False, factor_session_epoch=0)
        request = SimpleNamespace(state=SimpleNamespace())
        old = SimpleNamespace(credentials=jwt.encode(
            {"sub":"42","sid":"old","type":"access","exp":4102444800},
            settings.JWT_SECRET, algorithm=ALGORITHM,
        ))
        with (patch("app.core.deps.get_redis"),
              patch("app.core.deps.session_active", AsyncMock(return_value=True)),
              patch("app.core.deps.UserRepository") as repository):
            repository.return_value.get_by_id = AsyncMock(return_value=user)
            assert await get_current_user(request, old, Mock()) is user
            user.factor_session_epoch = 1  # Redis may still accept old SID.
            with pytest.raises(HTTPException) as error:
                await get_current_user(request, old, Mock())
            assert error.value.status_code == 401
            current = SimpleNamespace(credentials=create_access_token(42, "new", 1))
            assert await get_current_user(request, current, Mock()) is user

    asyncio.run(exercise())


def test_epoch_read_never_caches_positive_result():
    from app.services.token_service import factor_epoch_active

    async def exercise():
        with patch("app.core.database.AsyncSessionLocal") as factory:
            db = AsyncMock()
            factory.return_value.__aenter__.return_value = db
            db.scalar.side_effect = [0, 1, None, 1]
            assert await factor_epoch_active(42, 0)
            assert not await factor_epoch_active(42, 0)
            assert not await factor_epoch_active(42, 0)
            assert await factor_epoch_active(42, 1)
            assert db.scalar.await_count == 4
            query = str(db.scalar.await_args.args[0])
            assert "users.factor_session_epoch" in query and "users.id =" in query
            assert "users.is_active" in query and "users.is_bot_mfa" in query

    asyncio.run(exercise())


def test_egress_durable_epoch_even_when_redis_accepts_old_session(monkeypatch):
    from app.core import redis_client
    from app.services import token_service
    from app.ws.manager import ConnectionManager

    async def exercise():
        manager = ConnectionManager()
        persisted = 0
        calls = []
        first_started, release = asyncio.Event(), asyncio.Event()
        frames = []

        async def factor(ids):
            calls.append(ids)
            return {uid: persisted for uid in ids}

        async def old_send(payload):
            frames.append(payload)
            first_started.set()
            await release.wait()

        def socket(epoch, send):
            return SimpleNamespace(
                state=SimpleNamespace(sid=f"sid-{epoch}", factor_epoch=epoch),
                client_state=WebSocketState.CONNECTED, accept=AsyncMock(),
                send_json=AsyncMock(side_effect=send), close=AsyncMock(),
            )
        old = socket(0, old_send)
        new = socket(1, lambda _: None)
        monkeypatch.setattr(redis_client, "get_redis", lambda: object())
        monkeypatch.setattr(token_service, "active_egress_sessions", AsyncMock(side_effect=lambda redis, pairs: set(pairs)))
        monkeypatch.setattr(token_service, "active_factor_epochs", factor)
        await manager.connect(42, old)
        old_wrapper = next(iter(manager._connections[42]))
        try:
            await manager.send_socket(42, old, {"type": "already-authorized"})
            await asyncio.wait_for(first_started.wait(), 1)
            await manager.send_socket(42, old, {"type": "must-not-disclose"})
            persisted = 1
            release.set()
            await asyncio.wait_for(old_wrapper.task, 1)
            assert frames == [{"type": "already-authorized"}]
            old.close.assert_awaited_once()
            await manager.connect(42, new)
            await manager.send_socket(42, new, {"type": "valid-new-session"})
            await asyncio.wait_for(next(iter(manager._connections[42])).queue.join(), 1)
            new.send_json.assert_awaited_once_with({"type": "valid-new-session"})
            assert calls == [(42,), (42,), (42,)]
        finally:
            release.set()
            await manager.disconnect(42, old)
            await manager.disconnect(42, new)

    asyncio.run(exercise())


def test_ws_ticket_legacy_format_and_epoch_handshake():
    from app.routers.ws import websocket_endpoint
    from app.services.token_service import TokenService

    async def exercise():
        forged_state = SimpleNamespace()
        ws = SimpleNamespace(state=forged_state, close=AsyncMock())
        redis = Mock(set=AsyncMock(), getdel=AsyncMock())
        ticket = await TokenService().create_ws_ticket(42, "sid", redis, 7)
        redis.set.assert_awaited_once_with(f"ws:ticket:{ticket}", "42:sid:7", ex=30)
        user = SimpleNamespace(id=42, is_active=True, is_bot=False, factor_session_epoch=7)
        with (patch("app.routers.ws.get_redis", return_value=redis),
              patch("app.routers.ws.session_active", AsyncMock(return_value=True)),
              patch("app.routers.ws.AsyncSessionLocal"),
              patch("app.routers.ws.UserRepository") as repository,
              patch("app.routers.ws.WsSession") as session):
            repository.return_value.get_by_id = AsyncMock(return_value=user)
            session.return_value.connect = AsyncMock()
            session.return_value.run = AsyncMock()
            session.return_value.cleanup = AsyncMock()
            redis.getdel.return_value = "42:sid"
            await websocket_endpoint(ws, ticket)
            ws.close.assert_awaited_once_with(code=1008)
            session.assert_not_called()
            redis.getdel.return_value = "42:sid:7"
            await websocket_endpoint(ws, ticket)
            assert ws.state.factor_epoch == 7
            session.return_value.connect.assert_awaited_once()
            for malformed in ("42:sid:-1", "42:sid:01", "42:sid:1:2", "42:sid:9223372036854775808"):
                redis.getdel.return_value = malformed
                await websocket_endpoint(ws, ticket)
            assert session.call_count == 1
            user.factor_session_epoch = 0
            redis.getdel.return_value = "42:sid"
            await websocket_endpoint(ws, ticket)
            assert ws.state.factor_epoch == 0 and session.call_count == 2

    asyncio.run(exercise())


def test_totp_key_probe_bounded_and_full_restore_scan():
    from app.core.config import settings
    from app.crypto.totp import encrypt_seed
    from app.routers.health import check_totp_keys

    async def exercise():
        uid, cid = 42, "synthetic-credential"
        seed = "A" * 32
        valid = encrypt_seed(uid, cid, seed)
        db = AsyncMock()
        db.execute.return_value = Mock(all=Mock(return_value=[(uid, cid, valid)]))
        await check_totp_keys(db)
        wrong_key = "fe" * 32 if settings.CRYPTO_KEY != "fe" * 32 else "ed" * 32
        with patch.object(settings, "CRYPTO_KEY", wrong_key):
            with pytest.raises(RuntimeError, match="TOTP factor sample") as error:
                await check_totp_keys(db)
            assert valid not in str(error.value)
        damaged = (43, "other-credential", "v1:invalid")
        db.execute.return_value = Mock(all=Mock(return_value=[(uid, cid, valid), damaged]))
        await check_totp_keys(db)  # healthy sample does not mask offline corruption
        with pytest.raises(RuntimeError, match="enrolled TOTP factor"):
            await check_totp_keys(db, full=True)
        db.execute.side_effect = [
            Mock(all=Mock(return_value=[(uid, cid, valid)])),
            Mock(all=Mock(return_value=[])),
        ]
        await check_totp_keys(db, full=True)

    asyncio.run(exercise())


def test_redis_issuer_sid_cas_never_returns_code_on_denial():
    from app.services.password_recovery_store import PasswordRecoveryStore, recovery_digest
    import json

    async def exercise():
        redis = Mock(eval=AsyncMock(side_effect=[0, 1]))
        store = PasswordRecoveryStore(redis)
        assert await store.issue(5, 1, "x" * 64, "y" * 64, issuer_sid="old") is None
        code = await store.issue(5, 1, "x" * 64, "y" * 64, issuer_sid="new")
        assert code and code.startswith("msng_reset_")
        lua, key_count, target, issuer, version, sid, _, raw, *_ = redis.eval.await_args.args
        assert key_count == 4 and target == "password-reset:target:5" and issuer == "password-reset:issuer-epoch:1"
        assert version == "session:version:1" and sid == "refresh:1:new"
        assert lua.index("~= generation") < lua.index("redis.call('SET'")
        assert code not in raw and json.loads(raw)["digest"] == recovery_digest(code)

    asyncio.run(exercise())


def test_setup_parent_cancel_fallback_exact_digest():
    from app.services.totp_login_service import TotpLoginService, ticket_digest

    async def exercise():
        raw = "A" * 43
        db = Mock(scalar=AsyncMock(side_effect=[42, 42]), execute=AsyncMock(), commit=AsyncMock())
        service = TotpLoginService(db, Mock())
        with patch.object(service, "_locked", AsyncMock(side_effect=HTTPException(401))):
            await service.cancel(raw, "127.0.0.1", "v1", prelimited=True)
        db.commit.assert_awaited_once()
        statement = db.execute.await_args.args[0]
        sql, params = str(statement), statement.compile().params
        assert "totp_pending.parent_login_digest" in sql and "totp_pending.audience" in sql
        assert ticket_digest(raw) in params.values() and "v1" in params.values() and "recovery" in params.values()
        assert raw not in sql and raw not in params.values()

    asyncio.run(exercise())


def test_owner_recovery_refuses_getpass_echo_fallback():
    import warnings
    from getpass import GetPassWarning
    from app.core.config import settings
    from app.scripts.reset_owner_totp import main

    def warn():
        warnings.warn("synthetic terminal fallback", GetPassWarning)
        raise AssertionError("must fail before reading visible password")

    with (patch("app.scripts.reset_owner_totp.sys.stdin.isatty", return_value=True),
          patch("app.scripts.reset_owner_totp.sys.stderr.isatty", return_value=True),
          patch("app.scripts.reset_owner_totp.sys.argv", ["reset_owner_totp"]),
          patch("builtins.input", side_effect=[settings.ADMIN_USERNAME,"RESET OWNER TOTP"]),
          patch("app.scripts.reset_owner_totp.getpass", side_effect=lambda _: warn()),
          patch("app.scripts.reset_owner_totp.run", AsyncMock()) as run):
        with pytest.raises(SystemExit, match="скрытый ввод"):
            main()
        run.assert_not_awaited()


def test_ws_db_timeout_and_unavailable_fail_closed_and_aggregate(monkeypatch):
    from app.services import token_service
    from app.core import redis_client
    from app.ws import manager as module

    async def exercise():
        monkeypatch.setattr(redis_client, "get_redis", lambda: object())
        monkeypatch.setattr(token_service, "active_egress_sessions", AsyncMock(side_effect=lambda redis, pairs: set(pairs)))
        manager = module.ConnectionManager()
        from app.ws.factor_gate import FactorEpochBatcher
        manager._factor_gate = FactorEpochBatcher(query_timeout=.015)
        async def slow(ids):
            await asyncio.sleep(10)
        ws = SimpleNamespace(state=SimpleNamespace(sid="synthetic", factor_epoch=1))
        monkeypatch.setattr(token_service, "active_factor_epochs", slow)
        assert not await manager.session_can_send(1, ws)
        monkeypatch.setattr(token_service, "active_factor_epochs", AsyncMock(side_effect=RuntimeError("private")))
        assert not await manager.session_can_send(1, ws)
        assert manager.factor_gate_counts == {"checks":2,"timeout":1,"unavailable":1}
        assert manager._factor_gate.stats["db_checks"] == 2
        assert manager._factor_gate.stats["sql_batch_timeout"] == 1
        assert manager._factor_gate.stats["sql_batch_unavailable"] == 1
        await manager.close_factor_gate()

    asyncio.run(exercise())


def test_restore_helpers_ignore_inherited_enrollment_flag():
    import os
    from pathlib import Path
    import subprocess
    root = Path(__file__).resolve().parents[2]
    result = subprocess.run(
        ["bash","-c",'source deploy/selfhost/common.sh; [[ ! -v TOTP_ENROLLMENT_ENABLED ]]'],
        cwd=root, env={**os.environ,"TOTP_ENROLLMENT_ENABLED":"true"},
        capture_output=True, check=False,
    )
    assert result.returncode == 0
