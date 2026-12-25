"""Browse an organization member without silently creating relationships."""
import os

from playwright.sync_api import expect, sync_playwright

from tests.browser_interface import sign_in
from tests.browser_smoke import account, api, call, photo, users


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
                expect(page.get_by_text("Первое сообщение создаст диалог")).to_be_visible()
                assert call("/contacts", a, "GET") == []
                assert call("/chats/", a, "GET")["chats"] == []
                page.locator("textarea").fill("first directory message")
                page.get_by_label("Закрыть черновик", exact=True).click()
                assert call("/chats/", a, "GET")["chats"] == []
                page.get_by_title("Поиск", exact=True).click()
                page.get_by_placeholder("Поиск сотрудников...").fill(bob)
                page.locator("aside").get_by_text(bob, exact=True).first.click()
                page.get_by_role("button", name="Написать", exact=True).click()
                expect(page.locator("textarea")).to_have_value("first directory message")
                page.locator('input[type="file"]').set_input_files({
                    "name": "first.png", "mimeType": "image/png", "buffer": photo.getvalue(),
                })
                expect(page.locator('img[alt="preview"]')).to_be_visible()
                expect(page.get_by_role("button", name="Отправить", exact=True)).to_be_enabled()
                keys = []
                pattern = "**/chats/direct/messages"
                def lose_first_response(route):
                    keys.append(route.request.post_data_json["client_id"])
                    if len(keys) == 1:
                        assert route.fetch().ok
                        route.abort()
                    else:
                        route.continue_()
                page.route(pattern, lose_first_response)
                page.get_by_role("button", name="Отправить", exact=True).click()
                expect(page.locator("[data-msg-id]").filter(has_text="first directory message")).to_be_visible()
                assert len(keys) == 2 and keys[0] == keys[1]
                page.unroute(pattern)
                chats = call("/chats/", a, "GET")["chats"]
                assert len(chats) == 1 and chats[0]["other_user_id"] == bid
                history = call(f"/chats/{chats[0]['id']}/messages", a, "GET")["messages"]
                assert len(history) == 1 and history[0]["media_url"]
                assert any(c["contact_user_id"] == bid for c in call("/contacts", a, "GET"))
                assert not errors, errors
                print("PASS: cancellable mobile draft, no empty DM, attachment, lost response and atomic first send")
            finally:
                browser.close()
    finally:
        for token in users:
            api.delete("/users/me", headers={"Authorization": "Bearer " + token})
        api.close()


if __name__ == "__main__":
    main()
