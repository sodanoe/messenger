"""Optional code and settings chunks load only on demand; failed assets remain recoverable."""
import os

from playwright.sync_api import expect, sync_playwright

from tests.browser.support import account, call, cleanup_users, sign_in

CHUNKS = ("AboutPanel-", "AdminPanel-", "SessionsPanel-", "BlockedUsersPanel-", "HighlightedCode-", "PersonalRecoveryPanel-")
CODE = 'const lazyProof = "hello";'


def resources(page):
    return page.evaluate("performance.getEntriesByType('resource').map(e => e.name)")


def open_about(page):
    page.get_by_title("Профиль", exact=True).click()
    page.get_by_role("button", name="О приложении Версия и история изменений").click()


def open_chat(page):
    page.locator("aside").get_by_text("Lazy QA", exact=True).click()
    expect(page.locator(".chat-area textarea")).to_be_visible()


def main():
    admin = call("/auth/login", json={"username": "admin", "password": os.environ["ADMIN_PASSWORD"]})["access_token"]
    alice, a, _ = account(admin)
    cid = call("/chats/group", a, json={"name": "Lazy QA", "member_ids": []})["id"]
    path = f"/chats/{cid}"
    mid = call(path + "/messages", a, json={"content": "```js\n" + CODE + "\n```"})["id"]
    errors = []
    try:
        with sync_playwright() as pw:
            browser = pw.chromium.launch(executable_path=os.getenv("CHROMIUM_PATH"))
            try:
                page = sign_in(browser, alice, errors)
                assert not any(chunk in url for url in resources(page) for chunk in CHUNKS)
                with page.expect_response("**/assets/AboutPanel-*.js"):
                    open_about(page)
                expect(page.get_by_role("region", name="О приложении", exact=True)).to_be_visible()
                assert not any(chunk in url for url in resources(page) for chunk in CHUNKS[1:])
                page.get_by_title("Профиль", exact=True).click()
                with page.expect_response("**/assets/HighlightedCode-*.js"):
                    open_chat(page)
                row = page.locator(f'[data-msg-id="{mid}"]')
                expect(row.locator("pre code")).to_contain_text(CODE)
                expect(row.locator("pre code span").first).to_be_visible()
                page.context.grant_permissions(["clipboard-read", "clipboard-write"])
                row.get_by_role("button", name="Копировать", exact=True).click()
                expect(row.get_by_role("button", name="✓ Скопировано", exact=True)).to_be_visible()
                assert page.evaluate("navigator.clipboard.readText()") == CODE
                assert not any("PersonalRecoveryPanel-" in url for url in resources(page))
                page.get_by_title("Профиль",exact=True).click()
                with page.expect_response("**/assets/PersonalRecoveryPanel-*.js"):
                    page.get_by_role("button",name="Конфиденциальность Пароль и блокировки").click()
                expect(page.get_by_role("region",name="Резервные коды восстановления")).to_be_visible()
                assert not errors, errors
                page.close()

                # Separate fresh context: both optional imports fail once, as
                # when old hashed assets have been removed during deployment.
                failure_errors = []
                page = sign_in(browser, alice, failure_errors)
                blocked = []
                def fail(route):
                    blocked.append(route.request.url)
                    route.abort()
                page.route("**/assets/HighlightedCode-*.js", fail)
                page.route("**/assets/AboutPanel-*.js", fail)
                page.wait_for_timeout(250)
                page.route("**/version.json?*", lambda route: route.fulfill(json={"version":"99.0.0","commit":"abcdef012345"}))
                open_chat(page)
                row = page.locator(f'[data-msg-id="{mid}"]')
                expect(row.locator("pre code")).to_contain_text(CODE)
                expect(row.get_by_role("button", name="Копировать", exact=True)).to_be_visible()
                page.wait_for_function("() => document.querySelectorAll('pre code span').length === 0")
                editor = page.locator(".chat-area textarea")
                editor.fill("Draft survives optional asset failure")
                open_about(page)
                fallback = page.get_by_role("alert").filter(has_text="Не удалось загрузить раздел")
                expect(fallback).to_be_visible()
                expect(editor).to_have_value("Draft survives optional asset failure")
                assert {chunk for chunk in ("HighlightedCode-", "AboutPanel-") if any(chunk in url for url in blocked)} == {"HighlightedCode-", "AboutPanel-"}
                page.get_by_title("Профиль", exact=True).click()
                expect(page.get_by_role("button", name="Обновить приложение", exact=True)).to_be_visible()
                open_about(page)
                expect(fallback).to_be_visible()
                # No automatic reload; recovering must preserve the draft.
                page.unroute("**/assets/HighlightedCode-*.js")
                page.unroute("**/assets/AboutPanel-*.js")
                page.unroute("**/version.json?*")
                with page.expect_navigation(wait_until="domcontentloaded"):
                    fallback.get_by_role("button", name="Обновить приложение", exact=True).click()
                assert "_app_update=" in page.url
                expect(page.get_by_title("Профиль", exact=True)).to_be_visible()
                open_chat(page)
                expect(editor).to_have_value("Draft survives optional asset failure")
                expect(row.locator("pre code span").first).to_be_visible()
                open_about(page)
                expect(page.get_by_role("region", name="О приложении", exact=True)).to_be_visible()
                print("PASS: optional chunks deferred, highlighted copy, failed asset plaintext, update check and explicit draft-safe recovery")
            finally:
                browser.close()
    finally:
        call(path, a, "DELETE")
        cleanup_users()


if __name__ == "__main__":
    main()
