"""Archive and restore across devices without hiding history or draft."""
import os

from playwright.sync_api import expect, sync_playwright

from tests.browser.support import chat_action, cleanup_users, sign_in
from tests.browser.support import account, api, call


def main():
    admin = call("/auth/login", json={"username": "admin", "password": os.environ["ADMIN_PASSWORD"]})["access_token"]
    alice, a, _ = account(admin)
    bob, b, bid = account(admin)
    group = call("/chats/group", a, json={"name": "Archive UI QA", "member_ids": [bid]})["id"]
    path = f"/chats/{group}"
    root = call(path + "/messages", a, json={"content": "History retained"})["id"]
    call(path + "/messages", b, json={"content": "Thread retained", "thread_root_id": root})
    call(path + f"/messages/{root}/reactions", b, json={"emoji": "👍"})
    errors = []
    try:
        with sync_playwright() as pw:
            browser = pw.chromium.launch(executable_path=os.getenv("CHROMIUM_PATH"))
            try:
                first, second = sign_in(browser, alice, errors), sign_in(browser, bob, errors)
                for page in (first, second):
                    page.locator("aside").get_by_text("Archive UI QA", exact=True).first.click()
                    expect(page.locator("[data-msg-id]").filter(has_text="History retained")).to_be_visible()
                second.locator(".chat-area textarea").fill("Draft to retain")
                chat_action(first, "Профиль группы").click()
                first.get_by_text("Участники", exact=True).click()
                modal = first.get_by_role("dialog", name="Archive UI QA")
                first.once("dialog", lambda dialog: dialog.accept())
                modal.get_by_role("button", name="Архивировать чат", exact=True).click()
                expect(modal.get_by_role("button", name="Восстановить из архива", exact=True)).to_be_visible()
                expect(second.get_by_role("region", name="Архив").get_by_text("Archive UI QA", exact=True)).to_be_visible()
                expect(second.locator(".chat-area textarea")).to_have_count(0)
                expect(second.get_by_text("Чат архивирован. Доступно только чтение.", exact=True)).to_be_visible()
                row = second.locator("[data-msg-id]").filter(has_text="History retained")
                expect(row.get_by_title("Добавить реакцию", exact=True)).to_have_count(0)
                expect(row.get_by_title("Снять реакцию 👍", exact=True)).to_be_disabled()
                row.get_by_title("Открыть тред").click()
                expect(second.get_by_text("Thread retained", exact=True)).to_be_visible()
                expect(second.get_by_role("textbox", name="Ответ в треде")).to_have_count(0)
                second.get_by_role("button", name="Закрыть треды").click()
                second.set_viewport_size({"width": 390, "height": 780})
                row.hover()
                row.get_by_role("button", name="Действия с сообщением", exact=True).click()
                menu = second.get_by_role("dialog", name="Действия с сообщением", exact=True)
                expect(menu.get_by_role("button", name="Скопировать", exact=True)).to_be_visible()
                expect(menu.get_by_role("button", name="Открыть тред", exact=True)).to_be_visible()
                for action in ("Ответить", "Добавить реакцию", "Редактировать", "Удалить"):
                    expect(menu.get_by_role("button", name=action, exact=True)).to_have_count(0)
                menu.get_by_role("button", name="Закрыть меню", exact=True).click()
                second.set_viewport_size({"width":1280,"height":800})
                first.once("dialog", lambda dialog: dialog.accept())
                modal.get_by_role("button", name="Восстановить из архива", exact=True).click()
                expect(second.get_by_role("region", name="Архив")).to_have_count(0)
                expect(second.locator(".chat-area textarea")).to_have_value("Draft to retain")
                second.locator(".chat-area textarea").press("Enter")
                expect(second.locator("[data-msg-id]").filter(has_text="Draft to retain")).to_be_visible()
                assert not errors, errors
                print("PASS: archive/restore across devices, read-only timeline and thread, preserved draft")
            finally:
                browser.close()
    finally:
        api.patch(path + "/archive", headers={"Authorization": "Bearer " + a}, json={"archived": False})
        api.delete(path, headers={"Authorization": "Bearer " + a})
        cleanup_users()


if __name__ == "__main__":
    main()
