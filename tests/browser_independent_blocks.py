"""A profile block works before a conversation and syncs personal settings."""
import os

from playwright.sync_api import expect, sync_playwright

from tests.browser_blocked_users import open_privacy
from tests.browser_interface import sign_in
from tests.browser_smoke import account, api, call, users


def main():
    admin = call("/auth/login", json={"username": "admin", "password": os.environ["ADMIN_PASSWORD"]})["access_token"]
    alice, a, _ = account(admin)
    bob, _, bid = account(admin)
    errors = []
    try:
        with sync_playwright() as pw:
            browser = pw.chromium.launch(executable_path=os.getenv("CHROMIUM_PATH"))
            try:
                first, second = sign_in(browser, alice, errors), sign_in(browser, alice, errors)
                blocks = open_privacy(second)
                expect(blocks.get_by_text("Нет заблокированных пользователей")).to_be_visible()
                first.get_by_title("Поиск", exact=True).click()
                first.get_by_placeholder("Поиск сотрудников...").fill(bob)
                first.locator("aside").get_by_text(bob, exact=True).first.click()
                profile = first.get_by_role("region", name="Профиль пользователя")
                first.once("dialog", lambda dialog: dialog.accept())
                profile.get_by_role("button", name="Заблокировать", exact=True).click()
                expect(blocks.get_by_text("@" + bob, exact=True)).to_be_visible()
                expect(first.get_by_role("region", name="Каталог сотрудников").get_by_text("Ничего не найдено")).to_be_visible()
                assert call("/contacts", a, "GET") == []
                assert call("/chats/", a, "GET")["chats"] == []
                assert call("/users/me/blocked", a, "GET") == [{"user_id": bid, "username": bob}]
                second.once("dialog", lambda dialog: dialog.accept())
                blocks.get_by_label("Разблокировать пользователя " + bob).click()
                expect(blocks.get_by_text("Нет заблокированных пользователей")).to_be_visible()
                expect(first.locator("aside").get_by_text(bob, exact=True)).to_be_visible()
                assert call("/contacts", a, "GET") == []
                assert call("/chats/", a, "GET")["chats"] == []
                assert not errors, errors
                print("PASS: profile blocks before chat, private list and directory update across devices")
            finally:
                browser.close()
    finally:
        for token in users:
            api.delete("/users/me", headers={"Authorization": "Bearer " + token})
        api.close()


if __name__ == "__main__":
    main()
