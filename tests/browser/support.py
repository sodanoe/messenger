"""Shared browser fixture: each executable scenario runs in its own process."""
import io
import os
import uuid
from urllib.parse import urlparse
import httpx
from PIL import Image

API = os.environ.get("BASE_URL", "http://127.0.0.1:8000")
WEB = os.environ.get("WEB_URL", "http://127.0.0.1:5173")
assert all(urlparse(url).hostname in ("localhost", "127.0.0.1") for url in (API, WEB))
api = httpx.Client(base_url=API, timeout=15)
user_password = uuid.uuid4().hex
users = []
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


def sign_in(browser, username, errors):
    page = browser.new_page(viewport={"width": 1280, "height": 800})
    page.set_default_timeout(12000)
    page.on("pageerror", lambda e: errors.append(str(e)))
    page.goto(WEB)
    page.get_by_placeholder("admin").fill(username)
    page.locator('input[type="password"]').fill(user_password)
    page.get_by_text("Войти", exact=True).click()
    page.get_by_title("Профиль", exact=True).wait_for()
    return page


def open_privacy(page):
    page.get_by_title("Профиль", exact=True).click()
    page.get_by_role("button", name="Безопасность").click()
    return page.get_by_role("region", name="Заблокированные пользователи")


def settings(page):
    page.get_by_title("Профиль", exact=True).click()
    page.get_by_role("button", name="Настройки", exact=False).first.click()


def cleanup_users():
    for token in users:
        api.delete("/users/me", headers={"Authorization": "Bearer " + token})
    api.close()


def assert_bounded_history_window(box):
    """Check pixel overscan, not a row count tied to the retired bubble height."""
    stats = box.evaluate("""el => {
      const rows = [...el.querySelectorAll('[data-row-id]')].map(node => node.getBoundingClientRect());
      return {
        count: rows.length, loaded: Number(el.dataset.loaded), height: el.clientHeight,
        span: rows.length ? rows.at(-1).bottom - rows[0].top : 0,
        largest: rows.length ? Math.max(...rows.map(row => row.height)) : 0,
      };
    }""")
    # The 800px overscan on each side and two partially visible rows bound the
    # actual rendered surface. A 1000-message history must never mount all rows.
    assert 0 < stats["count"] <= min(100, stats["loaded"]), stats
    assert stats["span"] <= stats["height"] + 1600 + 2 * stats["largest"] + 32, stats
    return stats["count"]


def chat_action(page, name):
    """Use one conversation action in the compact header or its shared menu."""
    if name in ("Закреплённые сообщения", "Поиск по сообщениям", "Треды"):
        return page.locator('[data-chat-actions="ready"]').get_by_role("button", name=name, exact=True)
    menu = page.get_by_role("dialog", name="Действия чата", exact=True)
    if not menu.is_visible():
        page.get_by_role("button", name="Действия чата", exact=True).click()
    return menu.get_by_role("button", name=name, exact=True)


def wait_chat_kind(page, kind, language="ru"):
    label = "Действия чата" if language == "ru" else "Conversation actions"
    page.locator(f'[data-chat-kind="{kind}"][data-chat-actions="ready"]').get_by_role(
        "button", name=label, exact=True
    ).wait_for()


def message_action(page, row, name):
    """Open one phone sheet, keep the desktop direct actions."""
    if page.evaluate("matchMedia('(max-width: 767px)').matches"):
        row.get_by_role("button", name="Действия с сообщением", exact=True).click()
        return page.get_by_role("dialog", name="Действия с сообщением", exact=True).get_by_role("button", name=name, exact=True)
    row.hover()
    return row.get_by_title(name, exact=True)


def select_sidebar_filter(page, value):
    labels={"all":"Все чаты","unread":"Непрочитанные","direct":"Личные диалоги","channel":"Каналы","group":"Группы","archive":"Архив"}
    page.get_by_role("button",name="Фильтр чатов",exact=True).click()
    page.get_by_role("dialog",name="Фильтр чатов",exact=True).get_by_role("button",name=labels[value],exact=True).click()
