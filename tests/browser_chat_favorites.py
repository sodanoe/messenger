"""Private favorites, filtered single-copy sidebar, and mobile header controls."""
import os
from uuid import uuid4

from playwright.sync_api import expect, sync_playwright

from tests.browser_interface import sign_in
from tests.browser_smoke import account, api, call, users
from tests.browser_workspace_style import settings


def main():
    admin = call("/auth/login", json={"username": "admin", "password": os.environ["ADMIN_PASSWORD"]})["access_token"]
    alice, a, _ = account(admin)
    bob, b, bid = account(admin)
    group = call("/chats/group", a, json={"name": "Favorite group QA", "member_ids": [bid]})["id"]
    channel = call("/channels/", a, json={
        "name": "Favorite channel QA", "slug": "fav-ui-" + uuid4().hex[:8], "visibility": "public",
    })["id"]
    call("/contacts", a, json={"username": bob})
    direct = call("/chats/direct", a, json={"user_id": bid})["id"]
    errors = []
    try:
        with sync_playwright() as pw:
            browser = pw.chromium.launch(executable_path=os.getenv("CHROMIUM_PATH"))
            try:
                first, second, peer = sign_in(browser, alice, errors), sign_in(browser, alice, errors), sign_in(browser, bob, errors)
                for page in (first, second, peer):
                    page.locator("aside").get_by_text("Favorite group QA", exact=True).click()
                first.get_by_role("button", name="Добавить в избранное", exact=True).click()
                for page in (first, second):
                    expect(page.get_by_role("region", name="Избранное").get_by_text("Favorite group QA", exact=True)).to_be_visible()
                    expect(page.locator("aside").get_by_text("Favorite group QA", exact=True)).to_have_count(1)
                expect(peer.get_by_role("region", name="Избранное")).to_have_count(0)
                expect(peer.get_by_role("button", name="Добавить в избранное", exact=True)).to_be_visible()
                expect(second.get_by_role("button", name="Убрать из избранного", exact=True)).to_be_visible()
                filter_box = first.get_by_label("Фильтр чатов")
                filter_box.select_option("channel")
                expect(first.locator("aside").get_by_text("Favorite group QA", exact=True)).to_have_count(0)
                expect(first.locator("aside").get_by_text("Favorite channel QA", exact=False).first).to_be_visible()
                filter_box.select_option("direct")
                expect(first.locator("aside").get_by_text(bob, exact=True)).to_be_visible()
                expect(first.locator("aside").get_by_text("Favorite channel QA", exact=False)).to_have_count(0)
                filter_box.select_option("all")
                first.locator("aside").get_by_text("Favorite channel QA", exact=False).first.click()
                call(f"/chats/{group}/messages", b, json={"content": "Unread filter"})
                filter_box.select_option("unread")
                # The second device has the group visible so it may acknowledge
                # immediately; leave it before generating a new unread item.
                second.locator("aside").get_by_text(bob, exact=True).click()
                call(f"/chats/{group}/messages", b, json={"content": "Fresh unread item"})
                expect(first.get_by_role("region", name="Избранное").get_by_text("Favorite group QA", exact=True)).to_be_visible()
                filter_box.select_option("all")
                settings(first)
                first.get_by_role("button", name="Рабочий", exact=False).click()
                first.get_by_title("Профиль", exact=True).click()
                expect(first.get_by_role("region", name="Избранное").get_by_text("Favorite group QA", exact=True)).to_be_visible()
                expect(first.locator("aside").get_by_text("Favorite group QA", exact=True)).to_have_count(1)
                first.get_by_role("region", name="Избранное").get_by_text("Favorite group QA", exact=True).click()
                first.set_viewport_size({"width": 375, "height": 720})
                star = first.get_by_role("button", name="Убрать из избранного", exact=True)
                expect(star).to_be_visible()
                bounds = star.bounding_box()
                assert bounds and 0 <= bounds["x"] < bounds["x"] + bounds["width"] <= 375
                star.click()
                expect(first.get_by_role("button", name="Добавить в избранное", exact=True)).to_be_visible()
                expect(second.get_by_role("region", name="Избранное")).to_have_count(0)
                assert not errors, errors
                print("PASS: favorites private across devices, no duplicate, sidebar filters, workspace and mobile header")
            finally:
                browser.close()
    finally:
        for cid in (direct, group, channel):
            api.delete(f"/chats/{cid}", headers={"Authorization": "Bearer " + a})
        for token in users:
            api.delete("/users/me", headers={"Authorization": "Bearer " + token})
        api.close()


if __name__ == "__main__":
    main()
