"""Release notes are available from the avatar menu on desktop and mobile."""
import os

import httpx
from playwright.sync_api import expect, sync_playwright

from tests.browser.support import WEB, account, call, cleanup_users, sign_in


def main():
    admin = call("/auth/login", json={"username": "admin", "password": os.environ["ADMIN_PASSWORD"]})["access_token"]
    alice, _, _ = account(admin)
    release = httpx.get(WEB + "/version.json", timeout=10).raise_for_status().json()
    errors = []
    try:
        with sync_playwright() as pw:
            browser = pw.chromium.launch(executable_path=os.getenv("CHROMIUM_PATH"))
            try:
                page = sign_in(browser, alice, errors)
                page.get_by_title("Профиль", exact=True).click()
                menu = page.get_by_role("button", name="О приложении Версия и история изменений")
                expect(menu).to_be_visible()
                menu.click()
                panel = page.get_by_role("region", name="О приложении", exact=True)
                expect(panel).to_be_visible()
                expect(panel.get_by_role("link", name="MIT", exact=True)).to_have_attribute("href", "/LICENSE.txt")
                expect(panel.get_by_role("link", name="Лицензии сторонних компонентов")).to_have_attribute("href", "/THIRD_PARTY_NOTICES.txt")
                license_text = httpx.get(WEB + "/LICENSE.txt", timeout=10).raise_for_status().text
                notice_text = httpx.get(WEB + "/THIRD_PARTY_NOTICES.txt", timeout=10).raise_for_status().text
                assert "MIT License" in license_text and "Sergey Nogin (sodanoe)" in license_text
                assert "react@" in notice_text and "format@0.2.2" in notice_text and "highlightjs-vue@1.0.0" in notice_text
                assert "vite@" in notice_text and "rolldown@" in notice_text
                expect(panel.locator("[data-release-version]")).to_have_attribute("data-release-version", release["version"])
                expect(panel.locator("[data-build-version]")).to_have_attribute("data-build-version", release["commit"])
                entries = panel.locator("details")
                expect(entries).to_have_count(5)
                expect(entries.first.locator("summary")).to_contain_text("v" + release["version"])
                expect(entries.first).to_have_attribute("open", "")
                older = entries.nth(1)
                older.locator("summary").click()
                expect(older).to_have_attribute("open", "")
                expect(older.locator("li").first).to_be_visible()
                panel.get_by_role("button", name="Ещё версии", exact=True).click()
                expect(entries).to_have_count(10)
                expect(older.locator("li").first).to_be_visible()
                page.set_viewport_size({"width":390,"height":780})
                expect(panel).to_be_visible()
                page.get_by_role("button", name="О приложении — Назад к профилю", exact=True).click()
                expect(menu).to_be_visible()
                assert not errors, errors
                print("PASS: About menu, build identity, release notes, more history, mobile and back navigation")
            finally:
                browser.close()
    finally:
        cleanup_users()


if __name__ == "__main__":
    main()
