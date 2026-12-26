"""Orphan diagnostics run only by explicit admin request, without deletion."""
import os

from playwright.sync_api import expect, sync_playwright
from tests.browser.support import WEB, cleanup_users


def main():
    errors = []
    requests = []
    try:
        with sync_playwright() as pw:
            browser = pw.chromium.launch(executable_path=os.getenv("CHROMIUM_PATH"))
            try:
                page = browser.new_page(viewport={"width":360,"height":800})
                page.set_default_timeout(12000)
                page.on("pageerror",lambda e: errors.append(str(e)))
                page.on("request",lambda req: requests.append(req.url) if req.url.endswith("/admin/storage/orphan-report") else None)
                page.goto(WEB)
                page.get_by_placeholder("admin").fill("admin")
                page.locator("input[type=password]").fill(os.environ["ADMIN_PASSWORD"])
                page.get_by_text("Войти",exact=True).click()
                page.get_by_title("Профиль",exact=True).click()
                page.get_by_role("button",name="Админ-панель",exact=False).click()
                dialog = page.get_by_role("dialog",name="Админ-панель",exact=True)
                dialog.get_by_role("button",name="Хранилище",exact=True).click()
                panel = dialog.locator('article[aria-label="Диагностика медиа"]')
                button = panel.get_by_role("button",name="Проверить потерянные файлы",exact=True)
                expect(button).to_be_visible()
                assert not requests
                with page.expect_response(lambda response: response.url.endswith("/admin/storage/orphan-report")) as read:
                    button.click()
                assert read.value.status == 200 and len(requests)==1
                expect(panel.get_by_text("Потерянные файлы:",exact=False)).to_be_visible()
                expect(panel.get_by_text("Срок хранения (отдельно)",exact=True)).to_be_visible()
                expect(panel.get_by_text("Старые прикреплённые вложения по TTL",exact=False)).to_be_visible()
                assert not panel.get_by_role("button",name="Удалить",exact=False).count()
                assert page.evaluate("document.documentElement.scrollWidth <= window.innerWidth")
                assert not errors, errors
            finally:
                browser.close()
        print("PASS: explicit read-only mobile diagnostics, bounded aggregate results and distinct retention")
    finally:
        cleanup_users()


if __name__ == "__main__":
    main()
