"""Personal block list, no-chat unblock, and synchronization across devices."""
import os

from playwright.sync_api import expect, sync_playwright

from tests.browser.support import chat_action, cleanup_users, sign_in, open_privacy
from tests.browser.support import account, call




def main():
    admin = call("/auth/login", json={"username": "admin", "password": os.environ["ADMIN_PASSWORD"]})["access_token"]
    alice, a, _ = account(admin)
    bob, _, bid = account(admin)
    carol, _, cid = account(admin)
    for name in (bob, carol):
        call("/contacts", a, json={"username": name})
    call("/chats/direct", a, json={"user_id": bid})
    call(f"/contacts/{cid}/block", a)
    errors = []
    try:
        with sync_playwright() as pw:
            browser = pw.chromium.launch(executable_path=os.getenv("CHROMIUM_PATH"))
            try:
                first = sign_in(browser, alice, errors)
                second = sign_in(browser, alice, errors)
                # First device blocks from the conversation; second can unblock
                # even users who have no conversation. Both lists update live.
                first.locator("aside").get_by_text(bob, exact=True).click()
                chat_action(first, "Профиль пользователя").click()
                first.once("dialog", lambda dialog: dialog.accept())
                first.get_by_role("button", name="Заблокировать", exact=True).click()
                expect(first.get_by_role("button", name="Разблокировать", exact=True)).to_be_visible()
                first.get_by_title("Закрыть (Esc)").click()
                one = open_privacy(first)
                second.set_viewport_size({"width": 390, "height": 844})
                two = open_privacy(second)
                for region in (one, two):
                    expect(region.get_by_text("@" + bob, exact=True)).to_be_visible()
                    expect(region.get_by_text("@" + carol, exact=True)).to_be_visible()
                second.once("dialog", lambda dialog: dialog.accept())
                two.get_by_label("Разблокировать пользователя " + carol).click()
                expect(one.get_by_text("@" + carol, exact=True)).to_have_count(0)
                second.once("dialog", lambda dialog: dialog.accept())
                two.get_by_label("Разблокировать пользователя " + bob).click()
                for region in (one, two):
                    expect(region.get_by_text("Нет заблокированных пользователей")).to_be_visible()
                assert second.evaluate("document.documentElement.scrollWidth <= document.documentElement.clientWidth")
                assert not errors, errors
                print("PASS: blocked users desktop/mobile, no-chat unblock, live sync between devices")
            finally:
                browser.close()
    finally:
        cleanup_users()


if __name__ == "__main__":
    main()
