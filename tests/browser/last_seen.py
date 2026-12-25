"""Privacy switch and offline time stay synchronized across devices."""
import os

from playwright.sync_api import expect, sync_playwright

from tests.browser.support import account, api, call, cleanup_users, open_privacy, sign_in


def main():
    admin = call("/auth/login", json={"username":"admin","password":os.environ["ADMIN_PASSWORD"]})["access_token"]
    alice, a, _ = account(admin)
    bob, b, bid = account(admin)
    call("/contacts", a, json={"username":bob})
    cid = call("/chats/direct", a, json={"user_id":bid})["id"]
    errors = []
    try:
        with sync_playwright() as pw:
            browser = pw.chromium.launch(executable_path=os.getenv("CHROMIUM_PATH"))
            try:
                watcher = sign_in(browser, alice, errors)
                watcher.locator("aside").get_by_text(bob, exact=True).click()
                expect(watcher.locator(".chat-area").get_by_text("не в сети", exact=True)).to_be_visible()
                one, two = sign_in(browser, bob, errors), sign_in(browser, bob, errors)
                expect(watcher.locator(".chat-area").get_by_text("в сети", exact=True)).to_be_visible()
                open_privacy(one)
                open_privacy(two)
                switch1 = one.get_by_role("switch", name="Показывать время последней активности")
                switch2 = two.get_by_role("switch", name="Показывать время последней активности")
                expect(switch1).to_have_attribute("aria-checked","true")
                expect(switch2).to_have_attribute("aria-checked","true")
                switch1.click()
                expect(switch2).to_have_attribute("aria-checked","false")
                expect(watcher.locator(".chat-area").get_by_text("в сети", exact=True)).to_be_visible()
                switch2.click()
                expect(switch1).to_have_attribute("aria-checked","true")
                one.close()
                expect(watcher.locator(".chat-area").get_by_text("в сети", exact=True)).to_be_visible()
                two.close()
                seen = watcher.locator(".chat-area").get_by_text("Был(а) сегодня в", exact=False)
                expect(seen).to_be_visible(timeout=15000)
                call("/users/me/presence", b, "PATCH", json={"show_last_seen":False})
                expect(watcher.locator(".chat-area").get_by_text("не в сети", exact=True)).to_be_visible()
                expect(seen).to_have_count(0)
                call("/users/me/presence", b, "PATCH", json={"show_last_seen":True})
                expect(seen).to_be_visible(timeout=15000)
                watcher.set_viewport_size({"width":390,"height":800})
                expect(seen).to_be_visible()
                assert not errors, errors
                print("PASS: live offline time, mobile display, server privacy and two-device synchronization")
            finally:
                browser.close()
    finally:
        api.delete(f"/chats/{cid}", headers={"Authorization":"Bearer "+a})
        cleanup_users()


if __name__ == "__main__":
    main()
