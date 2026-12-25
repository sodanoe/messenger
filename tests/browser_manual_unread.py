"""Manual unread survives an open second device and clears when deliberately read."""
import os
import time

from playwright.sync_api import expect, sync_playwright

from tests.browser_interface import sign_in
from tests.browser_smoke import account, api, call, users


def main():
    admin = call("/auth/login", json={"username": "admin", "password": os.environ["ADMIN_PASSWORD"]})["access_token"]
    alice, a, _ = account(admin)
    bob, b, bid = account(admin)
    cid = call("/chats/group", a, json={"name": "Unread UI QA", "member_ids": [bid]})["id"]
    path = f"/chats/{cid}"
    mid = call(path + "/messages", b, json={"content": "Already read message"})["id"]
    errors = []

    def state():
        return next(chat for chat in call("/chats/", a, "GET")["chats"] if chat["id"] == cid)

    def wait_for(predicate):
        deadline = time.monotonic() + 10
        while time.monotonic() < deadline:
            value = state()
            if predicate(value):
                return value
            time.sleep(.15)
        raise AssertionError(state())

    try:
        with sync_playwright() as pw:
            browser = pw.chromium.launch(executable_path=os.getenv("CHROMIUM_PATH"))
            try:
                first, second = sign_in(browser, alice, errors), sign_in(browser, alice, errors)
                for page in (first, second):
                    page.locator("aside").get_by_text("Unread UI QA", exact=True).click()
                    expect(page.locator("[data-msg-id]").filter(has_text="Already read message")).to_be_visible()
                wait_for(lambda data: data["read_through"] == mid and not data["has_unread"])
                first.set_viewport_size({"width": 375, "height": 720})
                marker_button = first.get_by_role("button", name="Отметить непрочитанным", exact=True)
                expect(marker_button).to_be_visible()
                box = marker_button.bounding_box()
                assert box and 0 <= box["x"] < box["x"] + box["width"] <= 375
                marker_button.click()
                filter_box = first.get_by_label("Фильтр чатов")
                expect(filter_box).to_be_visible()
                filter_box.select_option("unread")
                expect(first.locator("aside").get_by_text("Unread UI QA", exact=True)).to_be_visible()
                marked = wait_for(lambda data: data["manual_unread_token"] and data["has_unread"])
                assert marked["read_through"] == mid

                # The other already-open device sees new traffic; its background
                # receipt may advance the read position but cannot clear the mark.
                next_mid = call(path + "/messages", b, json={"content": "Arrived while marked"})["id"]
                second.bring_to_front()
                expect(second.locator("[data-msg-id]").filter(has_text="Arrived while marked")).to_be_visible()
                updated = wait_for(lambda data: data["read_through"] == next_mid)
                assert updated["manual_unread_token"] == marked["manual_unread_token"] and updated["has_unread"]
                first.bring_to_front()
                first.locator("aside").get_by_text("Unread UI QA", exact=True).click()
                expect(first.locator("[data-msg-id]").filter(has_text="Arrived while marked")).to_be_visible()
                wait_for(lambda data: data["manual_unread_token"] is None and not data["has_unread"])
                second.get_by_label("Фильтр чатов").select_option("unread")
                expect(second.locator("aside").get_by_text("Unread UI QA", exact=True)).to_have_count(0)
                assert not errors, errors
                print("PASS: mobile mark unread, another open device preserves marker, explicit reopen clears it")
            finally:
                browser.close()
    finally:
        api.delete(path, headers={"Authorization": "Bearer " + a})
        for token in users:
            api.delete("/users/me", headers={"Authorization": "Bearer " + token})
        api.close()


if __name__ == "__main__":
    main()
