"""A closed direct dialog is personal, reversible, and reopens on delivery."""
import os

from playwright.sync_api import expect, sync_playwright

from tests.browser_interface import sign_in
from tests.browser_smoke import account, api, call, users


def close_dialog(page):
    page.get_by_title("Профиль контакта", exact=True).click()
    page.get_by_role("button", name="Закрыть диалог", exact=True).click()


def main():
    admin = call("/auth/login", json={"username": "admin", "password": os.environ["ADMIN_PASSWORD"]})["access_token"]
    alice, a, _ = account(admin)
    bob, b, bid = account(admin)
    call("/contacts", a, json={"username": bob})
    chat = call("/chats/direct", a, json={"user_id": bid})["id"]
    call(f"/chats/{chat}/messages", b, json={"content": "history retained"})
    errors = []
    try:
        with sync_playwright() as pw:
            browser = pw.chromium.launch(executable_path=os.getenv("CHROMIUM_PATH"))
            try:
                first, second = sign_in(browser, alice, errors), sign_in(browser, alice, errors)
                peer = sign_in(browser, bob, errors)
                for page in (first, second):
                    page.locator("aside").get_by_text(bob, exact=True).click()
                    expect(page.get_by_text("history retained", exact=True).last).to_be_visible()
                expect(peer.locator("aside").get_by_text(alice, exact=True)).to_be_visible()
                close_dialog(first)
                for page in (first, second):
                    expect(page.locator("aside").get_by_text(bob, exact=True)).to_have_count(0)
                    expect(page.get_by_title("К последнему сообщению")).to_have_count(0)
                expect(peer.locator("aside").get_by_text(alice, exact=True)).to_be_visible()

                first.reload()
                expect(first.locator("aside").get_by_text(bob, exact=True)).to_have_count(0)
                first.get_by_title("Поиск", exact=True).click()
                first.get_by_placeholder("Поиск контактов и пользователей...").fill(bob)
                expect(first.get_by_text("Диалог закрыт", exact=True)).to_be_visible()
                first.locator("aside").get_by_text(bob, exact=True).first.click()
                expect(first.get_by_title("К последнему сообщению")).to_have_text(bob)
                expect(first.locator("[data-msg-id]").filter(has_text="history retained")).to_be_visible()
                expect(second.locator("aside").get_by_text(bob, exact=True)).to_be_visible()

                first.set_viewport_size({"width": 390, "height": 844})
                close_dialog(first)
                expect(first.locator("aside").get_by_text(bob, exact=True)).to_have_count(0)
                call(f"/chats/{chat}/messages", b, json={"content": "new message reopens"})
                for page in (first, second):
                    expect(page.locator("aside").get_by_text(bob, exact=True)).to_be_visible()
                first.locator("aside").get_by_text(bob, exact=True).click()
                expect(first.locator("[data-msg-id]").filter(has_text="history retained")).to_be_visible()
                expect(first.locator("[data-msg-id]").filter(has_text="new message reopens")).to_be_visible()
                assert not errors, errors
                print("PASS: direct visibility desktop/mobile, two devices, peer preserved, search and new message reopen")
            finally:
                browser.close()
    finally:
        for token in users:
            api.delete("/users/me", headers={"Authorization": "Bearer " + token})
        api.close()


if __name__ == "__main__":
    main()
