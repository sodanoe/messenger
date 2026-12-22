"""Приёмочные тесты API на изолированном стенде с фикстурами tests/conftest.py."""

import io

import pytest
from PIL import Image


@pytest.fixture
def dialog(client, make_user):
    sender = make_user()
    recipient = make_user()
    headers = {"Authorization": f"Bearer {sender['token']}"}
    result = client.post(
        "/contacts", json={"username": recipient["username"]}, headers=headers
    )
    assert result.status_code == 201
    result = client.post(
        "/chats/direct", json={"user_id": recipient["id"]}, headers=headers
    )
    assert result.status_code == 201
    chat_url = f"/chats/{result.json()['id']}"
    try:
        yield chat_url + "/messages", headers
    finally:
        cleanup = client.delete(chat_url, headers=headers)
        assert cleanup.status_code == 204


def _send(client, dialog, **body):
    url, headers = dialog
    response = client.post(url, json=body, headers=headers)
    assert response.status_code == 201, response.text
    return response.json()


def _upload(client, headers):
    stream = io.BytesIO()
    Image.new("RGB", (4, 4), "blue").save(stream, format="PNG")
    response = client.post(
        "/media/upload",
        headers=headers,
        files={"file": ("sample.png", stream.getvalue(), "image/png")},
    )
    assert response.status_code == 200
    return response.json()


def test_photo_without_caption(client, dialog):
    url, headers = dialog
    media = _upload(client, headers)
    sent = _send(client, dialog, media_id=media["id"])
    assert sent["media_url"] == media["url"]
    response = client.get(url, headers=headers)
    assert response.status_code == 200
    stored = next(m for m in response.json()["messages"] if m["id"] == sent["id"])
    assert stored["media_url"] == media["url"]
    assert stored["content"] == ""


def test_deleted_original_hidden_in_old_reply(client, dialog):
    url, headers = dialog
    media = _upload(client, headers)
    original = _send(client, dialog, content="Оригинал", media_id=media["id"])
    reply = _send(client, dialog, content="Ответ", reply_to_id=original["id"])
    assert reply["reply_to"]["media_url"] == media["url"]
    deleted = client.delete(f"{url}/{original['id']}", headers=headers)
    assert deleted.status_code == 204
    history = client.get(url, headers=headers)
    assert history.status_code == 200
    messages = history.json()["messages"]
    assert all(m["id"] != original["id"] for m in messages)
    stored = next(m for m in messages if m["id"] == reply["id"])
    preview = stored.get("reply_to") or {}
    assert preview.get("content") != "Оригинал"
    assert not preview.get("media_url")


def test_cannot_create_reply_to_deleted_original(client, dialog):
    url, headers = dialog
    original = _send(client, dialog, content="Удалено")
    deleted = client.delete(f"{url}/{original['id']}", headers=headers)
    assert deleted.status_code == 204
    response = client.post(
        url, json={"content": "Ответ", "reply_to_id": original["id"]}, headers=headers
    )
    assert response.status_code in {404, 410}


def test_whitespace_edit_preserves_text(client, dialog):
    url, headers = dialog
    original = _send(client, dialog, content="Исходный текст")
    response = client.put(
        f"{url}/{original['id']}", json={"new_content": "   "}, headers=headers
    )
    assert response.status_code in {400, 422}
    history = client.get(url, headers=headers)
    assert history.status_code == 200
    msg = next(m for m in history.json()["messages"] if m["id"] == original["id"])
    assert msg["content"] == "Исходный текст"


def test_reaction_exceeds_database_limit(client, dialog):
    url, headers = dialog
    original = _send(client, dialog, content="Реакция")
    response = client.post(
        f"{url}/{original['id']}/reactions", json={"emoji": "x" * 33}, headers=headers
    )
    assert response.status_code in {400, 422}
