"""Exercise the channel UI through a real browser on an isolated local stack."""

import os
import uuid

from playwright.sync_api import expect, sync_playwright

from tests.browser.support import chat_action, cleanup_users, sign_in
from tests.browser.support import account, api, call


def create_channel(page, name, slug, private=False):
    page.get_by_role("button", name="Каталог каналов", exact=True).click()
    page.get_by_role("button", name="Создать канал", exact=True).click()
    page.get_by_label("Название канала", exact=True).fill(name)
    page.get_by_label("Адрес канала (#slug)", exact=True).fill(slug)
    if private:
        page.get_by_label("Видимость", exact=True).select_option("private")
    page.get_by_label("Описание (необязательно)", exact=True).fill("UI channel smoke")
    page.get_by_role("button", name="Создать канал", exact=True).click()
    expect(page.get_by_title("К последнему сообщению")).to_have_text(name)


def exercise(browser, owner, peer, owner_token, peer_token, channels):
    errors = []
    first = sign_in(browser, owner, errors)
    second = sign_in(browser, peer, errors)
    slug = "ui-" + uuid.uuid4().hex[:8]
    public_name = "Public UI channel"
    private_name = "Private UI channel"
    create_channel(first, public_name, slug)
    public = next(c for c in call("/channels/", owner_token, "GET")["channels"] if c["slug"] == slug)
    channels.append((public["id"], owner_token))
    second.get_by_role("button", name="Каталог каналов", exact=True).click()
    second.get_by_role("button", name=f"Вступить в #{slug}").click()
    expect(second.get_by_title("К последнему сообщению")).to_have_text(public_name)
    second.locator(".chat-area textarea").fill("Public channel message")
    second.locator(".chat-area textarea").press("Enter")
    expect(first.locator("[data-msg-id]").filter(has_text="Public channel message")).to_be_visible()

    private_slug = slug + "-private"
    create_channel(first, private_name, private_slug, private=True)
    private = next(c for c in call("/channels/", owner_token, "GET")["channels"] if c["slug"] == private_slug)
    channels.append((private["id"], owner_token))
    second.get_by_role("button", name="Каталог каналов", exact=True).click()
    expect(second.get_by_text(public_name, exact=True)).to_be_visible()
    expect(second.get_by_text(private_name, exact=True)).to_have_count(0)
    catalog = second.get_by_role("region", name="Каналы", exact=True)
    # The mobile chat Back stays mounted under the desktop layout, but must
    # not appear in the accessible tree or receive interaction here.
    main = second.get_by_role("main")
    expect(main.get_by_label("Назад к чатам", exact=True)).to_be_hidden()
    expect(main.get_by_role("button", name="Назад к чатам", exact=True)).to_have_count(0)
    catalog.get_by_role("button", name="Назад к чатам", exact=True).click()
    expect(catalog.get_by_role("button", name="Назад к чатам", exact=True)).to_have_count(0)
    expect(second.get_by_title("К последнему сообщению")).to_have_text(public_name)
    chat_action(first, "Профиль группы").click()
    first.get_by_text("Участники", exact=True).click()
    expect(first.get_by_text("Приватный канал", exact=False).last).to_be_visible()
    owner_delete = first.get_by_role("button", name="Удалить канал", exact=True)
    expect(owner_delete).to_be_visible()
    assert owner_delete.bounding_box()["y"] < first.get_by_text("Участники (", exact=False).bounding_box()["y"]
    confirmations = []
    first.once("dialog", lambda dialog: (confirmations.append(dialog.message), dialog.dismiss()))
    owner_delete.click()
    assert confirmations == ["Удалить канал необратимо?"]
    # Owner can find and invite a colleague without any contact or DM.
    assert call("/contacts", owner_token, "GET") == []
    first.get_by_role("searchbox", name="Найти сотрудника...").fill(peer)
    first.get_by_role("button", name=f"Добавить пользователя {peer}", exact=True).click()
    assert call("/contacts", owner_token, "GET") == []
    expect(first.get_by_title("Передать владение", exact=True)).to_be_visible()
    first.once("dialog", lambda dialog: dialog.accept())
    first.get_by_title("Передать владение", exact=True).click()
    expect(first.get_by_role("button", name="Покинуть канал", exact=True)).to_be_visible()
    expect(first.get_by_role("button", name="Удалить канал", exact=True)).to_have_count(0)
    channels[-1] = (private["id"], peer_token)
    first.once("dialog", lambda dialog: dialog.accept())
    first.get_by_role("button", name="Покинуть канал", exact=True).click()
    first.get_by_role("button", name="Каталог каналов", exact=True).click()
    expect(first.get_by_text(public_name, exact=True)).to_be_visible()
    expect(first.get_by_text(private_name, exact=True)).to_have_count(0)
    second.get_by_role("button", name="Каталог каналов", exact=True).click()
    second.get_by_role("button", name=f"Открыть #{private_slug}").click()
    expect(second.get_by_title("К последнему сообщению")).to_have_text(private_name)
    assert call(f"/channels/{private['id']}", peer_token, "GET")["role"] == "admin"
    assert not errors, errors
    print("PASS: UI create public/private, join, realtime, invite, transfer ownership, leave and privacy")
    first.close()
    second.close()


def main():
    channels = []
    admin = call("/auth/login", json={"username": "admin", "password": os.environ["ADMIN_PASSWORD"]})["access_token"]
    owner, a, _ = account(admin)
    peer, b, _ = account(admin)
    try:
        with sync_playwright() as pw:
            browser = pw.chromium.launch(executable_path=os.getenv("CHROMIUM_PATH"))
            try:
                exercise(browser, owner, peer, a, b, channels)
            finally:
                browser.close()
    finally:
        for channel_id, token in channels:
            api.delete(f"/chats/{channel_id}", headers={"Authorization": "Bearer " + token})
        cleanup_users()


if __name__ == "__main__":
    main()
