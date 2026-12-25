"""Browse an organization member without silently creating relationships."""
import os

from playwright.sync_api import expect, sync_playwright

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
                page = sign_in(browser, alice, errors)
                page.get_by_title("Поиск", exact=True).click()
                expect(page.get_by_role("region", name="Каталог сотрудников")).to_be_visible()
                expect(page.locator("aside").get_by_text(bob, exact=True)).to_be_visible()
                page.locator("aside").get_by_text(bob, exact=True).click()
                profile = page.get_by_role("region", name="Профиль пользователя")
                expect(profile.get_by_role("button", name="Написать", exact=True)).to_be_visible()
                assert call("/contacts", a, "GET") == []
                assert call("/chats/", a, "GET")["chats"] == []
                page.set_viewport_size({"width": 390, "height": 844})
                profile.get_by_role("button", name="Написать", exact=True).click()
                expect(page.get_by_title("К последнему сообщению")).to_have_text(bob)
                assert call("/contacts", a, "GET") == []
                page.locator("textarea").fill("first directory message")
                page.get_by_role("button", name="Отправить", exact=True).click()
                expect(page.locator("[data-msg-id]").filter(has_text="first directory message")).to_be_visible()
                assert any(c["contact_user_id"] == bid for c in call("/contacts", a, "GET"))
                assert not errors, errors
                print("PASS: people directory profile without contact/chat, first message and mobile")
            finally:
                browser.close()
    finally:
        for token in users:
            api.delete("/users/me", headers={"Authorization": "Bearer " + token})
        api.close()


if __name__ == "__main__":
    main()
