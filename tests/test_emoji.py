"""
Тесты: custom emoji — загрузка, список, дубли, валидация shortcode, удаление.
"""

import io
import uuid

import pytest

try:
    from PIL import Image

    HAS_PILLOW = True
except ImportError:
    HAS_PILLOW = False


def auth(token):
    return {"Authorization": f"Bearer {token}"}


def make_png_bytes() -> bytes:
    buf = io.BytesIO()
    img = Image.new("RGBA", (32, 32), color=(255, 0, 0, 255))
    img.save(buf, format="PNG")
    return buf.getvalue()


def _upload_emoji(client, token, shortcode=None):
    """Хелпер: загрузить emoji, вернуть dict с id и shortcode."""
    if shortcode is None:
        shortcode = f"test_{uuid.uuid4().hex[:6]}"
    png = make_png_bytes()
    resp = client.post(
        "/emojis/",
        data={"shortcode": shortcode},
        files={"file": (f"{shortcode}.png", io.BytesIO(png), "image/png")},
        headers=auth(token),
    )
    return resp, shortcode


@pytest.mark.skipif(not HAS_PILLOW, reason="Pillow not installed")
def test_upload_emoji_success(client, make_user, admin_token):
    alice = make_user()
    resp, shortcode = _upload_emoji(client, alice["token"])
    assert resp.status_code == 201
    data = resp.json()
    assert data["shortcode"] == shortcode
    assert "id" in data

    # Cleanup
    client.delete(f"/emojis/{data['id']}", headers=auth(alice["token"]))


@pytest.mark.skipif(not HAS_PILLOW, reason="Pillow not installed")
def test_emoji_appears_in_list(client, make_user):
    alice = make_user()
    resp, shortcode = _upload_emoji(client, alice["token"])
    assert resp.status_code == 201
    emoji_id = resp.json()["id"]

    emojis = client.get("/emojis/", headers=auth(alice["token"])).json()["emojis"]
    assert any(e["shortcode"] == shortcode for e in emojis)

    # Cleanup
    client.delete(f"/emojis/{emoji_id}", headers=auth(alice["token"]))


@pytest.mark.skipif(not HAS_PILLOW, reason="Pillow not installed")
def test_emoji_duplicate_shortcode(client, make_user):
    """Повторный shortcode → 409 Conflict."""
    alice = make_user()
    resp, shortcode = _upload_emoji(client, alice["token"])
    assert resp.status_code == 201
    emoji_id = resp.json()["id"]

    resp2, _ = _upload_emoji(client, alice["token"], shortcode=shortcode)
    assert resp2.status_code == 409

    # Cleanup
    client.delete(f"/emojis/{emoji_id}", headers=auth(alice["token"]))


def test_emoji_invalid_shortcode_spaces(client, make_user):
    """Shortcode с пробелами → 400."""
    alice = make_user()
    png = b"fake"
    resp = client.post(
        "/emojis/",
        data={"shortcode": "bad emoji"},
        files={"file": ("bad.png", io.BytesIO(png), "image/png")},
        headers=auth(alice["token"]),
    )
    assert resp.status_code == 400


def test_emoji_invalid_shortcode_special_chars(client, make_user):
    """Shortcode со спецсимволами → 400."""
    alice = make_user()
    png = b"fake"
    resp = client.post(
        "/emojis/",
        data={"shortcode": "emoji!@#"},
        files={"file": ("bad.png", io.BytesIO(png), "image/png")},
        headers=auth(alice["token"]),
    )
    assert resp.status_code == 400


@pytest.mark.skipif(not HAS_PILLOW, reason="Pillow not installed")
def test_delete_emoji_removes_from_list(client, make_user):
    alice = make_user()
    resp, shortcode = _upload_emoji(client, alice["token"])
    assert resp.status_code == 201
    emoji_id = resp.json()["id"]

    del_resp = client.delete(f"/emojis/{emoji_id}", headers=auth(alice["token"]))
    assert del_resp.status_code == 204

    emojis = client.get("/emojis/", headers=auth(alice["token"])).json()["emojis"]
    assert not any(e["shortcode"] == shortcode for e in emojis)


@pytest.mark.skipif(not HAS_PILLOW, reason="Pillow not installed")
def test_delete_emoji_image_returns_404(client, make_user):
    """
    После удаления emoji GET /emojis/{shortcode}.png → 404.
    Проверяем что файл физически недоступен через API.
    """
    alice = make_user()
    resp, shortcode = _upload_emoji(client, alice["token"])
    assert resp.status_code == 201
    emoji_id = resp.json()["id"]

    # Проверяем что файл доступен до удаления
    img_resp = client.get(f"/emojis/{shortcode}.png", headers=auth(alice["token"]))
    assert img_resp.status_code == 200

    # Удаляем
    client.delete(f"/emojis/{emoji_id}", headers=auth(alice["token"]))

    # Теперь должен быть 404
    img_resp2 = client.get(f"/emojis/{shortcode}.png", headers=auth(alice["token"]))
    assert img_resp2.status_code == 404


@pytest.mark.skipif(not HAS_PILLOW, reason="Pillow not installed")
def test_emoji_extension_forced_by_content_type(client, make_user):
    """Расширение сохранённого файла берётся из ВАЛИДНОГО content_type,
    а не из filename — даже если filename подсовывает .svg/.html.

    Regression для бага: раньше ext = filename.rsplit(".", 1)[-1],
    что позволяло сохранить файл как evil_xxx.svg и получить
    Content-Type: image/svg+xml от /media (stored XSS)."""
    alice = make_user()
    shortcode = f"ext_{uuid.uuid4().hex[:6]}"
    png = make_png_bytes()

    resp = client.post(
        "/emojis/",
        data={"shortcode": shortcode},
        # Реальный PNG, но filename выглядит как .svg
        files={"file": ("evil.svg", io.BytesIO(png), "image/png")},
        headers=auth(alice["token"]),
    )
    assert resp.status_code == 201
    data = resp.json()

    assert data["url"].endswith(".png"), (
        f"URL должен оканчиваться на .png независимо от filename, "
        f"получили: {data['url']!r}"
    )
    assert ".svg" not in data["url"]

    client.delete(f"/emojis/{data['id']}", headers=auth(alice["token"]))


def test_emoji_svg_with_spoofed_png_content_type_rejected(client, make_user):
    """SVG-пейлоад с поддельным Content-Type: image/png должен быть
    отклонён (400) — PIL не может декодировать SVG как изображение.

    Это буквально payload из эксплойта бага #9: <script> внутри SVG,
    отправленный с Content-Type: image/png и filename=evil.svg."""
    alice = make_user()
    shortcode = f"svg_{uuid.uuid4().hex[:6]}"

    svg_payload = (
        b'<svg xmlns="http://www.w3.org/2000/svg">'
        b"<script>alert(document.cookie)</script></svg>"
    )

    resp = client.post(
        "/emojis/",
        data={"shortcode": shortcode},
        files={"file": ("evil.svg", io.BytesIO(svg_payload), "image/png")},
        headers=auth(alice["token"]),
    )
    assert resp.status_code == 400, (
        f"SVG/HTML с поддельным image/png должен давать 400, "
        f"получили {resp.status_code}: {resp.text}"
    )

    # Убедимся, что emoji НЕ создан — shortcode свободен
    resp2 = client.post(
        "/emojis/",
        data={"shortcode": shortcode},
        files={"file": (f"{shortcode}.png", io.BytesIO(make_png_bytes()), "image/png")}
        if HAS_PILLOW
        else {"file": (f"{shortcode}.png", io.BytesIO(svg_payload), "image/png")},
        headers=auth(alice["token"]),
    )
    if HAS_PILLOW:
        assert resp2.status_code == 201, (
            "Shortcode не должен быть занят отклонённой загрузкой"
        )
        client.delete(f"/emojis/{resp2.json()['id']}", headers=auth(alice["token"]))


@pytest.mark.skipif(not HAS_PILLOW, reason="Pillow not installed")
def test_only_uploader_or_admin_can_delete_shared_emoji(client, make_user, admin_token):
    owner, peer = make_user(), make_user()
    response, shortcode = _upload_emoji(client, owner["token"])
    emoji = response.raise_for_status().json()
    try:
        assert emoji["can_delete"]
        for token, expected in ((owner["token"], True),(peer["token"], False),(admin_token, True)):
            items = client.get("/emojis/",headers=auth(token)).raise_for_status().json()["emojis"]
            assert next(item for item in items if item["id"]==emoji["id"])["can_delete"] is expected
        assert client.delete(f"/emojis/{emoji['id']}",headers=auth(peer["token"])).status_code==403
        image = client.get(emoji["url"]).raise_for_status()
        assert image.headers["x-content-type-options"]=="nosniff"
        assert client.get(f"/emojis/{shortcode}.png").raise_for_status().content==image.content
    finally:
        client.delete(f"/emojis/{emoji['id']}",headers=auth(admin_token)).raise_for_status()


def test_admin_account_cannot_be_deleted(client, admin_token):
    assert client.delete("/users/me",headers=auth(admin_token)).status_code==403
    assert client.get("/users/me",headers=auth(admin_token)).raise_for_status().json()["is_admin"]


@pytest.mark.skipif(not HAS_PILLOW, reason="Pillow not installed")
def test_custom_reaction_has_same_url_in_rest_and_ws(client, make_user):
    import json
    from websockets.sync.client import connect
    owner,peer=make_user(),make_user()
    a,b=auth(owner["token"]),auth(peer["token"])
    emoji,_=_upload_emoji(client,owner["token"])
    data=emoji.raise_for_status().json()
    token=f":{data['shortcode']}:"
    group=client.post("/chats/group",headers=a,json={"name":"Sticker reaction","member_ids":[peer["id"]]}).raise_for_status().json()["id"]
    path=f"/chats/{group}"
    try:
        msg=client.post(path+"/messages",headers=a,json={"content":"reaction"}).raise_for_status().json()["id"]
        ticket=client.post("/auth/ws/ticket",headers=b).raise_for_status().json()["ticket"]
        wsurl=str(client.base_url).rstrip("/").replace("http","ws",1)+"/ws?ticket="+ticket
        with connect(wsurl,open_timeout=5) as ws:
            ws.send("ping:sync")
            for _ in range(10):
                if json.loads(ws.recv(timeout=5))["type"]=="pong":
                    break
            client.post(path+f"/messages/{msg}/reactions",headers=a,json={"emoji":token}).raise_for_status()
            for _ in range(10):
                event=json.loads(ws.recv(timeout=5))
                if event["type"]=="reaction_update":
                    break
            else:
                raise AssertionError("Missing reaction update")
            rendered=client.get(path+"/messages",headers=b).raise_for_status().json()["messages"][0]["reactions"]
            assert rendered==event["reactions"]
            assert rendered[0]["custom_emoji_url"]==data["url"]
        client.delete(f"/emojis/{data['id']}",headers=a).raise_for_status()
        rendered=client.get(path+"/messages",headers=b).raise_for_status().json()["messages"][0]["reactions"]
        assert rendered[0]["emoji"]==token and not rendered[0].get("custom_emoji_url")
        client.delete(path+f"/messages/{msg}/reactions/{token}",headers=a).raise_for_status()
    finally:
        client.delete(f"/emojis/{data['id']}",headers=a)
        client.delete(path,headers=a).raise_for_status()
