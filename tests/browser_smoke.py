"""Проверка UI на отдельной локальной БД с запущенными FastAPI и Vite."""

import io
import os
import uuid
from urllib.parse import urlparse

import httpx
from PIL import Image
from playwright.sync_api import sync_playwright

API = os.environ.get("BASE_URL", "http://127.0.0.1:8000")
WEB = os.environ.get("WEB_URL", "http://127.0.0.1:5173")
assert all(urlparse(url).hostname in ("localhost", "127.0.0.1") for url in (API, WEB))
api = httpx.Client(base_url=API, timeout=15)
user_password = uuid.uuid4().hex
users = []
chat_ids = []
photo = io.BytesIO()
Image.new("RGB", (240, 160), "teal").save(photo, format="PNG")


def call(path, token=None, method="POST", **opts):
    headers = {"Authorization": "Bearer " + token} if token else {}
    r = api.request(method, path, headers=headers, **opts)
    r.raise_for_status()
    return r.json() if r.content else None


def account(admin):
    name = "qa_" + uuid.uuid4().hex[:10]
    invite = call("/auth/invite", admin)["code"]
    token = call(
        "/auth/register",
        json=dict(username=name, password=user_password, invite_code=invite),
    )["access_token"]
    users.append(token)
    return name, token, call("/users/me", token, "GET")["id"]


def check_page(page):
    errors = []
    page.on("pageerror", lambda error: errors.append(str(error)))
    page.on(
        "response",
        lambda r: (
            print("HTTP", r.status, urlparse(r.url).path) if r.status >= 400 else None
        ),
    )
    page.set_default_timeout(10000)
    admin = call(
        "/auth/login",
        json=dict(
            username=os.getenv("ADMIN_USERNAME", "admin"),
            password=os.environ["ADMIN_PASSWORD"],
        ),
    )["access_token"]
    alice, a, _ = account(admin)
    bob, b, bid = account(admin)
    call(
        "/users/me/avatar",
        b,
        files={"file": ("avatar.png", photo.getvalue(), "image/png")},
    )
    group = call("/chats/group", a, json={"name": "History QA", "member_ids": [bid]})[
        "id"
    ]
    chat_ids.append(group)
    url = f"/chats/{group}/messages"
    media = call(
        "/media/upload", b, files={"file": ("photo.png", photo.getvalue(), "image/png")}
    )
    for i in range(120):
        call(
            url,
            b,
            json={
                "content": f"Сообщение {i}",
                "media_id": media["id"] if i in (0, 15, 32, 55, 111) else None,
            },
        )
    page.goto(WEB)
    page.get_by_placeholder("admin").fill(alice)
    page.locator('input[type="password"]').fill(user_password)
    page.get_by_text("Войти", exact=True).click()
    try:
        with page.expect_response(f"**/chats/{group}/read") as read_response:
            page.get_by_text("History QA", exact=True).first.click()
        assert read_response.value.ok
    except Exception:
        print("Read smoke diagnostics:", page.evaluate("""() => {
          const el=document.querySelector('[data-message-scroll]');
          return {hidden:document.hidden, box:el && {dataset:{...el.dataset}, top:el.scrollTop,
            height:el.scrollHeight, client:el.clientHeight,
            first:el.querySelector('[data-msg-id]')?.dataset.msgId,
            last:[...el.querySelectorAll('[data-msg-id]')].at(-1)?.dataset.msgId},
            errors: document.body.innerText.slice(0,1000)};
        }"""), "page errors", errors)
        print("Server unread:", next(c for c in call("/chats/", a, "GET")["chats"] if c["id"] == group))
        raise
    page.locator("img[alt=photo]").first.wait_for()
    page.wait_for_timeout(500)
    rows = page.locator("[data-msg-id]")
    box = page.locator("[data-message-scroll]")
    assert box.get_attribute("data-loaded") == "50" and 0 < rows.count() < 50, (
        rows.count()
    )

    def group_unread():
        return next(c for c in call("/chats/", a, "GET")["chats"] if c["id"] == group)[
            "has_unread"
        ]

    assert not group_unread()
    print(
        "first page",
        rows.last.evaluate(
            "el=>{const box=el.closest('[data-message-scroll]');return [box.className,box.scrollHeight,box.scrollTop,box.clientHeight,getComputedStyle(box).scrollBehavior]}"
        ),
        errors,
    )
    assert (
        rows.last.evaluate(
            "el=>{const box=el.closest('[data-message-scroll]');return box.scrollHeight-box.scrollTop-box.clientHeight}"
        )
        < 3
    )
    for target in [100, 120]:
        box.evaluate("box=>box.scrollTop=115")
        page.wait_for_timeout(450)
        ident, y = rows.first.evaluate("""el=>{
          const box=el.closest('[data-message-scroll]');
          box.scrollTop=59;
          return [el.dataset.msgId,el.getBoundingClientRect().top];
        }""")
        page.wait_for_function(
            "n=>Number(document.querySelector('[data-message-scroll]').dataset.loaded)===n",
            arg=target,
        )
        page.wait_for_timeout(700)
        anchor = page.locator(f'[data-msg-id="{ident}"]')
        delta = anchor.bounding_box()["y"] - y
        print("rows", target, "anchor delta", delta)
        assert abs(delta) < 2
    msg = call(url, b, json={"content": "Live QA"})
    page.get_by_text("Live QA", exact=True).last.wait_for()
    page.wait_for_timeout(250)
    assert box.get_attribute("data-loaded") == "121" and rows.count() < 60
    delta = anchor.bounding_box()["y"] - y
    print("live anchor delta", delta)
    assert abs(delta) < 2
    assert group_unread(), (
        "Scrolling through old history must not acknowledge new messages"
    )
    with page.expect_response(f"**/chats/{group}/read") as read_response:
        page.get_by_role("button", name="Новые сообщения ↓").click()
    assert read_response.value.ok and not group_unread()
    print("Explicit read, scroll and jump passed")
    reply = call(url, b, json={"content": "Reply QA", "reply_to_id": msg["id"]})
    quote = page.locator(f'[data-msg-id="{reply["id"]}"]')
    quote.wait_for()
    assert "Live QA" in quote.inner_text()
    call(url + "/" + str(msg["id"]), b, "DELETE")
    page.wait_for_function(
        "el=>!el.innerText.includes('Live QA')", arg=quote.element_handle()
    )
    page.get_by_title("Профиль группы", exact=True).click()
    page.get_by_text("Участники", exact=True).click()
    page.get_by_label("Добавить фото группы").set_input_files(
        {"name": "group.png", "mimeType": "image/png", "buffer": photo.getvalue()}
    )
    page.get_by_text("Сменить фото группы", exact=True).wait_for()
    page.keyboard.press("Escape")
    page.get_by_title("Поиск", exact=True).click()
    page.get_by_placeholder("Поиск сотрудников...").fill(bob)
    page.locator("aside").get_by_text(bob, exact=True).first.click()
    page.get_by_role("button", name="Написать", exact=True).click()
    page.get_by_text("Первое сообщение создаст диалог").wait_for()
    assert not any(c.get("other_user_id") == bid for c in call("/chats/", a, "GET")["chats"])
    page.locator("textarea").fill("DM smoke")
    page.locator("textarea").press("Enter")
    page.locator("[data-msg-id]").get_by_text("DM smoke", exact=True).wait_for()
    page.locator('.chat-area img[alt="Аватар"]').first.wait_for()
    direct = next(
        c for c in call("/chats/", a, "GET")["chats"] if c.get("other_user_id") == bid
    )
    chat_ids.append(direct["id"])
    assert (
        call("/chats/" + str(direct["id"]) + "/messages", b, "GET")["messages"][0][
            "content"
        ]
        == "DM smoke"
    )
    editor = page.locator("textarea")
    pattern = f"**/chats/{direct['id']}/messages"
    keys = []

    def lose_first_response(route):
        if route.request.method != "POST":
            route.continue_()
            return
        keys.append(route.request.post_data_json["client_id"])
        if len(keys) == 1:
            assert route.fetch().ok
            route.abort()
        else:
            route.continue_()

    page.route(pattern, lose_first_response)
    editor.fill("lost-response")
    with page.expect_response(pattern) as recovered:
        editor.press("Enter")
    assert recovered.value.json()["deduplicated"]
    assert len(keys) == 2 and keys[0] == keys[1]
    page.unroute(pattern)
    history = call(f"/chats/{direct['id']}/messages", b, "GET")["messages"]
    assert [m["content"] for m in history].count("lost-response") == 1
    print("Lost HTTP response, one persisted message passed")
    editor.fill("Draft for bob")
    sidebar = page.locator("aside")
    sidebar.get_by_text("History QA", exact=True).first.click()
    page.get_by_title("Профиль группы", exact=True).wait_for()
    assert editor.input_value() == ""
    editor.fill("Draft for the group")
    sidebar.get_by_text(bob, exact=True).first.click()
    page.get_by_title("Профиль пользователя", exact=True).wait_for()
    assert editor.input_value() == "Draft for bob"

    # Lose the HTTP request after the user has typed the next message.
    pattern = f"**/chats/{direct['id']}/messages"

    def fail_send(route):
        if route.request.method != "POST":
            route.continue_()
            return
        editor.fill("Second draft")
        route.abort()

    page.route(pattern, fail_send)
    editor.press("Enter")
    restore = page.get_by_role("button", name="Вернуть в поле")
    restore.wait_for()
    page.unroute(pattern)
    assert editor.input_value() == "Second draft"
    sidebar.get_by_text("History QA", exact=True).first.click()
    page.get_by_title("Профиль группы", exact=True).wait_for()
    assert editor.input_value() == "Draft for the group" and not restore.count()
    sidebar.get_by_text(bob, exact=True).first.click()
    restore.wait_for()
    assert editor.input_value() == "Second draft"
    editor.fill("")
    restore.click()
    assert editor.input_value() == "Draft for bob"
    editor.fill("")
    print("Draft isolation and failed send recovery passed")
    page.get_by_title("Профиль", exact=True).click()
    page.locator("aside input[type=file]").first.set_input_files(
        {"name": "me.png", "mimeType": "image/png", "buffer": photo.getvalue()}
    )
    page.get_by_text("Сменить фото", exact=True).wait_for()
    page.reload()
    page.locator('button[title="Профиль"] img').wait_for()
    page.get_by_title("Профиль", exact=True).click()
    page.get_by_text("Конфиденциальность", exact=True).click()
    new_password = uuid.uuid4().hex
    for i, pw in enumerate([user_password, new_password, new_password]):
        page.locator("aside input[type=password]").nth(i).fill(pw)
    page.get_by_text("Сохранить", exact=True).click()
    page.get_by_placeholder("admin").wait_for()
    other = page.context.new_page()
    other.set_default_timeout(10000)
    other.goto(WEB)
    other.get_by_placeholder("admin").fill(bob)
    other.locator('input[type="password"]').fill(user_password)
    other.get_by_text("Войти", exact=True).click()
    other.get_by_title("Профиль", exact=True).wait_for()
    page.bring_to_front()
    page.get_by_placeholder("admin").fill(alice)
    page.locator('input[type="password"]').fill(new_password)
    page.get_by_text("Войти", exact=True).click()
    page.get_by_title("Профиль", exact=True).click()
    other.get_by_placeholder("admin").wait_for()
    other.close()
    assert page.evaluate("Boolean(localStorage.getItem('msng_token'))")
    print("Account change in a second tab passed")
    with page.expect_response("**/auth/logout") as response:
        page.get_by_text("Выйти из аккаунта", exact=True).click()
    assert response.value.status == 204
    page.reload()
    page.get_by_placeholder("admin").wait_for()
    assert not page.evaluate("localStorage.getItem('msng_token')")
    users[0] = call("/auth/login", json=dict(username=alice, password=new_password))[
        "access_token"
    ]
    assert not errors, errors
    print("Browser smoke passed")


if __name__ == "__main__":
    with sync_playwright() as pw:
        browser = pw.chromium.launch(executable_path=os.getenv("CHROMIUM_PATH"))
        context = browser.new_context(viewport={"width": 1280, "height": 800})
        page = context.new_page()
        try:
            check_page(page)
        finally:
            browser.close()
            for cid in chat_ids:
                api.delete(
                    f"/chats/{cid}", headers={"Authorization": "Bearer " + users[0]}
                )
            for token in users:
                api.delete("/users/me", headers={"Authorization": "Bearer " + token})
            api.close()
