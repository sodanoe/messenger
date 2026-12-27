"""Rich v1 canonical format and bound encryption, no network/DB."""
import base64
import json
from pathlib import Path

import pytest
from pydantic import ValidationError

from app.schemas.rich import (
    MAX_CANONICAL_BYTES, MAX_PLAIN_CODEPOINTS, MAX_RAW_HTTP_BYTES,
    RichDocument, RichJSONError, RichJSONTooLarge, canonical_rich_bytes,
    decode_canonical_rich, plain_projection, strict_rich_json, validate_rich_href,
)
from app.services.rich_content import rich_trigger_token, scan_rich_mentions


GOLDENS = json.loads((Path(__file__).parent.parent / "fixtures" / "rich_v1.json").read_text())


@pytest.mark.parametrize("fixture", GOLDENS["valid"], ids=lambda item: item["name"])
def test_shared_rich_golden(fixture):
    document = RichDocument.model_validate(fixture["input"])
    assert document.model_dump(mode="json", exclude_none=True) == fixture["canonical"]
    assert plain_projection(document) == fixture["projection"]
    scan = scan_rich_mentions(document, group_chat=True)
    assert scan.personal == set(fixture["personal"])
    assert scan.groups == set(fixture["groups"])
    canonical = canonical_rich_bytes(document)
    assert canonical_rich_bytes(decode_canonical_rich(canonical)) == canonical


@pytest.mark.parametrize("fixture", GOLDENS["invalid"], ids=lambda item: item["name"])
def test_shared_invalid_golden(fixture):
    with pytest.raises(ValidationError):
        RichDocument.model_validate(fixture["input"])


def paragraph(*runs):
    return {"type": "paragraph", "runs": list(runs)}


def run(text, *marks):
    return {"text": text, "marks": list(marks)}


def doc(*blocks):
    return RichDocument.model_validate({"blocks": list(blocks)})


def test_limits_unicode_scalars_and_serialized_bytes():
    # 32,768 astral scalars, not UTF-16 code units; max UTF-8 text still fits.
    document = doc(paragraph(run("🛰" * MAX_PLAIN_CODEPOINTS)))
    assert len(plain_projection(document)) == MAX_PLAIN_CODEPOINTS
    assert len(canonical_rich_bytes(document)) <= MAX_CANONICAL_BYTES
    with pytest.raises(ValidationError):
        doc(paragraph(run("🛰" * (MAX_PLAIN_CODEPOINTS + 1))))
    # Separators themselves count toward the projection.
    with pytest.raises(ValidationError):
        doc(paragraph(run("x" * MAX_PLAIN_CODEPOINTS)), paragraph())
    # Adjacent identical marks/empty runs cannot bypass raw aggregate count.
    with pytest.raises(ValidationError):
        doc(paragraph(*(run("") for _ in range(600))), paragraph(*(run("") for _ in range(425))))
    with pytest.raises(ValidationError):
        doc(*(paragraph() for _ in range(257)))
    list_block = {"type": "bullet_list", "items": [{"runs": []}] * 129}
    with pytest.raises(ValidationError):
        doc(list_block, list_block)
    # Large but individually valid URLs may not inflate a tiny visible text
    # into an oversized canonical document.
    marks = [{"type": "link", "href": "https://example.invalid/" + "a" * 1900 + str(i)}
             for i in range(128)]
    with pytest.raises(ValidationError):
        doc(paragraph(*(run("x", mark) for mark in marks)))


@pytest.mark.parametrize("raw", [
    b'{"a":1,"a":2}', b'{"x":{"y":2,"y":3}}', b'{"x":NaN}',
    b'{"x":"\xff"}', b'{"x":1', b'[' * 17 + b']' * 17,
])
def test_strict_json_rejects_malformed_ambiguous_or_deep(raw):
    with pytest.raises(RichJSONError):
        strict_rich_json(raw)


def test_raw_json_budget_and_quoted_delimiters():
    with pytest.raises(RichJSONTooLarge):
        strict_rich_json(b" " * (MAX_RAW_HTTP_BYTES + 1))
    value = {"text": "[{" * 100 + '\\"}'}
    assert strict_rich_json(json.dumps(value).encode()) == value
    with pytest.raises(RichJSONError, match="Noncanonical"):
        decode_canonical_rich(json.dumps({"blocks": [paragraph(run("x"))]}).encode())


@pytest.mark.parametrize("text", ["a\x00b", "a\rb", "a\x1fb", "a\x7fb", "a\x85b", "\ud800"])
def test_invalid_scalar_text(text):
    with pytest.raises(ValidationError):
        doc(paragraph(run(text)))


@pytest.mark.parametrize("href", [
    "https://example.invalid/x?q=1", "http://localhost:8080/a", "https://[::1]:8443/foo",
    "https://xn--e1afmkfd.xn--p1ai/путь", "mailto:test@example.invalid?subject=Hello",
])
def test_link_exact_valid(href):
    assert validate_rich_href(href) == href


@pytest.mark.parametrize("href", [
    "javascript:alert(1)", "data:text/html,x", "file:///tmp/x", "blob:x", "//example.invalid",
    "/relative", "https://", "https://user@example.invalid", "https://user:pw@example.invalid",
    "https://host:99999", "https://host:", "https://host:0", "https://foo\\bar",
    "https://evil.invalid/\u202eabc", "https://exa mple.invalid", "https://host/%00\x00",
    "https://%40example.invalid", "https://256.256.256.256", "mailto://example.invalid",
    "mailto:?subject=x", "mailto:a@b?subject=%0D%0Abcc:x@y",
])
def test_link_rejects_unsafe(href):
    with pytest.raises(ValueError):
        validate_rich_href(href)


def test_mentions_use_exact_cross_run_occurrences_and_eligibility():
    document = doc(
        paragraph(run("😀 @user"), run("_name", {"type": "bold"}), run(" @here", {"type": "italic"})),
        {"type": "bullet_list", "items": [
            {"runs": [run("@alice"), run("_code", {"type": "code"})]},
            {"runs": [run("@{Name with spaces}")]},
        ]},
    )
    scan = scan_rich_mentions(document, group_chat=True)
    assert scan.personal == {"user_name", "Name with spaces"}
    assert scan.groups == {"here"}
    assert [(item.block, item.item, item.start, item.end, item.username, item.group)
            for item in scan.occurrences] == [
        (0, None, 2, 12, "user_name", None),
        (0, None, 13, 18, "here", "here"),
        (1, 1, 0, 19, "Name with spaces", None),
    ]
    assert scan_rich_mentions(document, group_chat=False).personal == {"user_name", "here", "Name with spaces"}


def test_rich_webhook_trigger_only_normal_visible_paragraph():
    assert rich_trigger_token(doc(paragraph(), paragraph(run(" !ping ", {"type": "bold"})))) == "!ping"
    assert rich_trigger_token(doc(paragraph(run("!ping", {"type": "code"})))) == ""
    assert rich_trigger_token(doc(paragraph(run("!ping", {"type": "link", "href": "https://example.invalid"})))) == ""
    assert rich_trigger_token(doc(paragraph(run("!pi"), run("ng", {"type": "code"})))) == ""
    assert rich_trigger_token(doc({"type": "code_block", "text": "!ping\nhello"}, paragraph(run("!ping")))) == ""
    assert rich_trigger_token(doc({"type": "bullet_list", "items": [{"runs": [run("!ping")]}]})) == ""


def test_rich_encryption_canonical_binding_projection_and_revision(monkeypatch):
    from app.core.config import settings
    from app.crypto.rich import (
        RichIntegrityError, decrypt_rich_document, encrypt_rich_document, rich_content_revision,
    )
    from app.crypto.service import encrypt_text, _get_key

    document = doc(paragraph(run("a"), run("bc", {"type": "bold"}), run("d")))
    # Same visible projection, distinct style-only document.
    edited = doc(paragraph(run("a"), run("bc", {"type": "italic"}), run("d")))
    projection = plain_projection(document)
    projected = encrypt_text(projection)
    cipher = encrypt_rich_document(1, 2, 3, projected, document)
    result = decrypt_rich_document(1, 2, 3, projected, cipher)
    assert result.document == document and result.projection == "abcd"
    assert result.revision == rich_content_revision(1, 2, 3, projected, cipher)
    assert "abcd" not in cipher and "bold" not in cipher
    # Fresh nonces for both projection and document even for mark-only change.
    next_projected = encrypt_text(plain_projection(edited))
    next_cipher = encrypt_rich_document(1, 2, 3, next_projected, edited)
    assert next_projected != projected and next_cipher != cipher
    assert decrypt_rich_document(1, 2, 3, next_projected, next_cipher).revision != result.revision
    # Cross-row swap, projection-ciphertext swap, tampering and malformed prefix.
    for args in ((2, 2, 3, projected, cipher), (1, 4, 3, projected, cipher),
                 (1, 2, 4, projected, cipher), (1, 2, 3, next_projected, cipher),
                 (1, 2, 3, projected, next_cipher), (1, 2, 3, projected, "v2:" + cipher[4:])):
        with pytest.raises(RichIntegrityError, match="Cannot read rich content"):
            decrypt_rich_document(*args)
    raw = bytearray(base64.b64decode(cipher[4:]))
    raw[-1] ^= 1
    with pytest.raises(RichIntegrityError):
        decrypt_rich_document(1, 2, 3, projected, "rv1:" + base64.b64encode(raw).decode())
    with pytest.raises(RichIntegrityError):
        encrypt_rich_document(1, 2, 3, encrypt_text("different"), document)
    try:
        # Rich HKDF is master-key keyed; legacy key cache also cleared for
        # this synthetic wrong-key probe, then restored for other tests.
        with monkeypatch.context() as patch:
            patch.setattr(settings, "CRYPTO_KEY", "fe" * 32 if settings.CRYPTO_KEY != "fe" * 32 else "ed" * 32)
            _get_key.cache_clear()
            with pytest.raises(RichIntegrityError, match="Cannot read rich content"):
                decrypt_rich_document(1, 2, 3, projected, cipher)
    finally:
        _get_key.cache_clear()
    assert decrypt_rich_document(1, 2, 3, projected, cipher).document == document


def test_resolved_rich_occurrences_reserved_braced_and_code():
    from app.services.rich_content import resolved_rich_mentions

    document = doc(paragraph(run("@channel @{channel} @"), run("alice", {"type": "bold"}), run(" @alice", {"type": "code"})))
    stored = [{"username": "channel", "user_id": 8}, {"username": "alice", "user_id": 9}]
    result = resolved_rich_mentions(document, stored, None, group_chat=True)
    assert [(item["kind"], item["username"], item["start"], item["end"]) for item in result] == [
        ("user", "channel", 9, 19), ("user", "alice", 20, 26),
    ]
    assert resolved_rich_mentions(document, [], None, group_chat=True) == []


def test_rich_http_guard_capabilities_and_rollout(monkeypatch):
    import asyncio

    asyncio.run(_exercise_rich_http_guard(monkeypatch))


async def _exercise_rich_http_guard(monkeypatch):
    from httpx import ASGITransport, AsyncClient
    from types import SimpleNamespace
    from unittest.mock import AsyncMock

    from app.core.config import settings
    from app.core.deps import get_db, get_message_writer
    from app.main import app, api_v1
    from app.services.message_service import MessageService

    api_v1.dependency_overrides[get_message_writer] = lambda: SimpleNamespace(id=1)
    api_v1.dependency_overrides[get_db] = lambda: None
    fake_send = AsyncMock(side_effect=RuntimeError("should not write"))
    monkeypatch.setattr(MessageService, "send_message", fake_send)
    monkeypatch.setattr(settings, "RICH_V1_WRITE_ENABLED", False)
    body = {"content_format": "rich-v1", "rich_content": {"blocks": [paragraph(run("x"))]},
            "client_id": "bd0db287-00ca-435c-a9ae-72fc8bee89c0"}
    path = "/api/v1/chats/1/messages/rich"
    try:
        async with AsyncClient(transport=ASGITransport(app=app), base_url="http://test") as client:
            response = await client.get("/api/v1/capabilities")
            assert response.headers["cache-control"] == "no-store"
            assert response.json()["rich_v1_limits"] == GOLDENS["limits"]
            assert response.json()["rich_v1_write_enabled"] is False
            assert (await client.get("/capabilities")).status_code == 404
            assert (await client.post("/chats/1/messages/rich", json=body)).status_code in (404, 405)
            assert (await client.post(path, json=body)).status_code == 409
            monkeypatch.setattr(settings, "RICH_V1_WRITE_ENABLED", True)
            assert (await client.get("/api/v1/capabilities")).json()["rich_v1_write_enabled"] is True
            response = await client.post(path, json={**body, "secret-extra-user-value": "secret-value"})
            assert response.status_code == 422 and "secret" not in response.text
            response = await client.post(path, content=b'{"rich_content":0,"rich_content":1}',
                                         headers={"Content-Type": "application/json"})
            assert response.status_code == 422
            response = await client.post(path, content=b'{' + b'x' * (512 * 1024),
                                         headers={"Content-Type": "application/json"})
            assert response.status_code == 413
            response = await client.post(path, content=b"{}", headers={"Content-Type": "text/plain"})
            assert response.status_code == 415
            response = await client.post(path, content=b"{}", headers={"Content-Type": "application/json", "Content-Encoding": "gzip"})
            assert response.status_code == 415
            for repeated in ("@a " * 257, "@here " * 257):
                invalid = {**body, "rich_content": {"blocks": [paragraph(run(repeated))]}}
                assert (await client.post(path, json=invalid)).status_code == 422

            async def stream_too_large():
                for _ in range(9):
                    yield b"x" * (64 * 1024)

            response = await client.post(path, content=stream_too_large(), headers={"Content-Type": "application/json"})
            assert response.status_code == 413
            assert fake_send.await_count == 0
    finally:
        api_v1.dependency_overrides.pop(get_message_writer, None)
        api_v1.dependency_overrides.pop(get_db, None)


def test_rich_budget_prefix_keeps_delivery_order_and_atomic_thread_pair():
    from app.services.rich_budget import rich_prefix

    rows = [(10, 90), (11, 80), (12, 70), (13, 60), (14, 50), (15, 40)]
    rich_ids = {item for row in rows for item in row}
    assert rich_prefix(rows, rich_ids, lambda row: row) == rows[:4]
    assert rich_prefix(rows, set(), lambda row: row) == rows
    # Delivery versions and IDs need not be monotonic in the same order.
    versions = [(1, 200), (2, 170), (3, 10), (4, 45), (5, 9), (6, 55),
                (7, 5), (8, 8), (9, 15), (10, 6), (11, 999)]
    rich_ids = {row[1] for row in versions if row[1] not in {45, 999}}
    assert rich_prefix(versions, rich_ids, lambda row: [row[1]]) == versions[:9]


def test_rich_ws_pending_includes_inflight_and_disconnects_on_overflow(monkeypatch):
    import asyncio
    from types import SimpleNamespace
    from unittest.mock import AsyncMock
    from starlette.websockets import WebSocketState
    from app.ws.manager import ConnectionManager

    async def exercise():
        manager = ConnectionManager()
        monkeypatch.setattr(manager, "session_can_send", AsyncMock(return_value=True))
        release = asyncio.Event()
        entered = asyncio.Event()

        async def send(_payload):
            entered.set()
            await release.wait()

        socket = SimpleNamespace(client_state=WebSocketState.CONNECTED, accept=AsyncMock(),
                                 send_json=AsyncMock(side_effect=send), close=AsyncMock())
        await manager.connect(1, socket)
        wrapper = next(iter(manager._connections[1]))
        payload = {"type": "new_message", "content_format": "rich-v1"}
        await manager.send_to(1, payload)
        await asyncio.wait_for(entered.wait(), 1)
        for _ in range(7):
            assert await manager.send_to(1, payload)
        assert wrapper.rich_pending == 8 and wrapper.queue.qsize() == 7
        assert not await manager.send_to(1, payload)
        assert not await manager.has_connection(1)
        socket.close.assert_awaited_once()
        release.set()
        await asyncio.wait_for(wrapper.task, 1)
        await manager.close_factor_gate()

    asyncio.run(exercise())


def test_outgoing_rich_worker_rechecks_visible_trigger_and_never_exports_doc(monkeypatch):
    import asyncio
    from datetime import datetime, timezone
    from types import SimpleNamespace
    from unittest.mock import AsyncMock, MagicMock

    from app.crypto.rich import encrypt_rich_document
    from app.crypto.service import encrypt_text
    from app.services import outgoing_webhook_worker as worker
    from app.services.outgoing_webhook_service import enqueue_outgoing

    async def verify():
        hook = SimpleNamespace(target_url="https://example.invalid/hook", trigger="!qa", chat_id=3,
                               secret_encrypted=encrypt_text("synthetic-secret"))
        message = SimpleNamespace(id=1, chat_id=3, sender_id=2, content_format="rich-v1",
                                  created_at=datetime.now(timezone.utc))
        db = AsyncMock()
        db.execute.return_value = MagicMock()
        db.execute.return_value.one_or_none.return_value = (hook, message)
        context = MagicMock()
        context.__aenter__ = AsyncMock(return_value=db)
        context.__aexit__ = AsyncMock(return_value=None)
        monkeypatch.setattr(worker, "AsyncSessionLocal", lambda: context)
        monkeypatch.setattr(worker, "allowed_hosts", lambda: frozenset({"example.invalid"}))
        claim = worker.Claim(7, 8, 1)

        def set_doc(document):
            message.content_encrypted = encrypt_text(plain_projection(document))
            message.rich_content_encrypted = encrypt_rich_document(
                message.id, message.chat_id, message.sender_id, message.content_encrypted, document,
            )

        set_doc(doc(paragraph(run("!qa", {"type": "bold"}), run(" visible", {"type": "link", "href": "https://hidden.invalid"}))))
        accepted = await worker.load_payload(claim)
        assert json.loads(accepted.body)["text"] == "!qa visible"
        assert b"hidden.invalid" not in accepted.body and b"rich_content" not in accepted.body

        # A style-only edit can make a previously visible trigger code or
        # link text; the worker's fresh bound read must refuse that delivery.
        for document in (
            doc(paragraph(run("!qa", {"type": "code"}), run(" visible"))),
            doc(paragraph(run("!qa", {"type": "link", "href": "https://hidden.invalid"}), run(" visible"))),
            doc({"type": "code_block", "text": "!qa visible"}),
            doc({"type": "bullet_list", "items": [{"runs": [run("!qa visible")]}]}),
        ):
            set_doc(document)
            assert await worker.load_payload(claim) is None
        # An empty semantic trigger never falls back to projection text.
        monkeypatch.setattr("app.services.outgoing_webhook_service.allowed_hosts", lambda: frozenset({"example.invalid"}))
        empty = AsyncMock()
        await enqueue_outgoing(empty, 3, 1, "!qa visible", trigger="")
        empty.execute.assert_not_awaited()

    asyncio.run(verify())



def test_browser_runner_checks_both_actual_capabilities(monkeypatch):
    from io import BytesIO
    from tests.local import runner

    env = {"RICH_V1_WRITE_ENABLED":"true", "BASE_URL":"http://127.0.0.1:19001/api/v1",
           "SECOND_BASE_URL":"http://127.0.0.1:19002/api/v1"}
    calls = []
    actual = [True, True]

    def open_capabilities(url, timeout):
        calls.append(url)
        return BytesIO(json.dumps({"rich_v1_write_enabled":actual[len(calls)-1]}).encode())

    monkeypatch.setattr(runner, "require_local_qa", lambda _env: None)
    monkeypatch.setattr(runner.OPENER, "open", open_capabilities)
    runner.require_browser_rich_mode(env, True)
    assert calls == [env["BASE_URL"] + "/capabilities", env["SECOND_BASE_URL"] + "/capabilities"]
    calls.clear()
    with pytest.raises(RuntimeError, match="flag disagree"):
        runner.require_browser_rich_mode(env, False)
    assert not calls
    actual[1] = False
    with pytest.raises(RuntimeError, match="capability disagrees"):
        runner.require_browser_rich_mode(env, True)


def test_selfhost_does_not_inherit_rich_rollout_switch(monkeypatch):
    import os
    import subprocess
    root = Path(__file__).resolve().parents[2]
    result = subprocess.run(
        ["bash","-c",'source deploy/selfhost/common.sh; [[ ! -v RICH_V1_WRITE_ENABLED ]]'],
        cwd=root, env={**os.environ,"RICH_V1_WRITE_ENABLED":"true"}, capture_output=True,
    )
    assert result.returncode == 0
