"""Update notice, no automatic reload, protected draft and cache-busted navigation."""
import os

import httpx
from playwright.sync_api import expect, sync_playwright

from tests.browser.support import WEB, account, api, call, cleanup_users, sign_in


def main():
    admin = call("/auth/login", json={"username": "admin", "password": os.environ["ADMIN_PASSWORD"]})["access_token"]
    alice, a, _ = account(admin)
    cid = call("/chats/group", a, json={"name":"Update QA","member_ids":[]})["id"]
    path = f"/chats/{cid}"
    local = httpx.get(WEB + "/version.json", timeout=10).raise_for_status().json()
    remote = dict(local)
    errors = []
    requests = []
    try:
        with sync_playwright() as pw:
            browser = pw.chromium.launch(executable_path=os.getenv("CHROMIUM_PATH"))
            try:
                page = sign_in(browser, alice, errors)
                page.wait_for_timeout(250)

                def respond(route):
                    requests.append(route.request.url)
                    route.fulfill(json=remote)

                page.route("**/version.json?*", respond)

                def check():
                    with page.expect_response("**/version.json?*"):
                        page.evaluate("window.dispatchEvent(new Event('online'))")

                button = page.get_by_role("button", name="Обновить приложение", exact=True)
                check()
                expect(button).to_have_count(0)
                remote.clear()
                remote.update({"version":"invalid","commit":"bad"})
                check()
                expect(button).to_have_count(0)
                remote.clear()
                remote.update({"version":"99.0.0","commit":"abcdef012345"})
                before = page.url
                check()
                expect(button).to_be_visible()
                assert page.url == before and len(set(requests)) == len(requests)

                page.locator("aside").get_by_text("Update QA", exact=True).click()
                editor = page.locator(".chat-area textarea")
                # A normal text draft is saved; simulate a full local storage
                # device so the update still requires confirmation.
                page.evaluate("""() => {
                    window.originalStorageSet = Storage.prototype.setItem;
                    Storage.prototype.setItem = function(key, value) {
                        if (key.startsWith('msng_draft_v1:')) throw new DOMException('Quota','QuotaExceededError');
                        return window.originalStorageSet.call(this,key,value);
                    };
                }""")
                editor.fill("Unsaved work")
                page.once("dialog", lambda dialog: dialog.dismiss())
                button.click()
                expect(editor).to_have_value("Unsaved work")
                assert page.url == before
                page.evaluate("() => { Storage.prototype.setItem = window.originalStorageSet; }")

                pending = []
                def hold(route):
                    if route.request.method == "POST":
                        pending.append(route)
                    else:
                        route.continue_()
                page.route(f"**/chats/{cid}/messages", hold)
                editor.fill("Send in progress")
                editor.press("Enter")
                for _ in range(20):
                    if pending:
                        break
                    page.wait_for_timeout(100)
                assert pending
                button.click()
                expect(page.get_by_text("Дождитесь завершения отправки или загрузки", exact=True)).to_be_visible()
                assert page.url == before
                pending[0].continue_()
                expect(page.locator("[data-msg-id]").filter(has_text="Send in progress")).to_be_visible()

                page.set_viewport_size({"width":390,"height":780})
                page.locator(".chat-area").get_by_role("button",name="Назад к чатам",exact=True).click()
                expect(button).to_be_visible()
                with page.expect_navigation(wait_until="domcontentloaded"):
                    button.click()
                assert "_app_update=99.0.0-abcdef012345-" in page.url
                expect(page.get_by_title("Профиль",exact=True)).to_be_visible()
                assert not errors, errors
                print("PASS: update notice, invalid metadata ignored, draft cancel, active send protected, manual mobile cache-busted navigation")
            finally:
                browser.close()
    finally:
        api.delete(path, headers={"Authorization":"Bearer "+a})
        cleanup_users()


if __name__ == "__main__":
    main()
