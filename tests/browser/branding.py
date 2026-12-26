"""Check the real built brand in both languages and both public build contexts."""
import json
import os
from pathlib import Path

import httpx
from playwright.sync_api import expect, sync_playwright

from tests.browser.support import WEB, call, cleanup_users


def main():
    brand = json.loads(Path("frontend/src/branding.json").read_text(encoding="utf-8"))
    manifest = httpx.get(WEB+"/manifest.json", timeout=10).raise_for_status().json()
    assert manifest["name"] == brand["name"] and manifest["short_name"] == brand["short_name"]
    assert manifest["start_url"] == "/" and "id" not in manifest and "scope" not in manifest
    assert call("/openapi.json", method="GET")["info"]["title"] == brand["name"]+" API"
    for field in ("favicon","apple_touch_icon","icon_192","icon_512"):
        httpx.get(WEB+brand[field], timeout=10).raise_for_status()
    errors = []
    try:
        with sync_playwright() as pw:
            browser = pw.chromium.launch(executable_path=os.getenv("CHROMIUM_PATH"))
            try:
                for locale in ("ru","en"):
                    page = browser.new_page(viewport={"width":1280,"height":800})
                    page.set_default_timeout(12000)
                    page.on("pageerror", lambda e: errors.append(str(e)))
                    page.add_init_script(f"localStorage.setItem('msng_language', {json.dumps(locale)})")
                    page.goto(WEB)
                    expect(page.get_by_text(brand["wordmark"],exact=True)).to_be_visible()
                    expect(page).to_have_title(brand["name"])
                    expect(page.locator("meta[name=apple-mobile-web-app-title]")).to_have_attribute("content",brand["short_name"])
                    expect(page.locator("link[rel=icon]")).to_have_attribute("href",brand["favicon"])
                    page.get_by_placeholder("admin").fill("admin")
                    page.locator("input[type=password]").fill(os.environ["ADMIN_PASSWORD"])
                    page.get_by_role("button",name="Войти" if locale=="ru" else "Sign in",exact=True).last.click()
                    profile = page.get_by_title("Профиль" if locale=="ru" else "Profile",exact=True)
                    profile.click()
                    about = "О приложении" if locale=="ru" else "About"
                    page.get_by_role("button", name=about+" "+("Версия и история изменений" if locale=="ru" else "Version and release history")).click()
                    panel = page.get_by_role("region", name=about,exact=True)
                    expect(panel.get_by_role("heading",name=brand["name"],exact=True)).to_be_visible()
                    expect(panel.locator("img").first).to_have_attribute("src",brand["favicon"])
                    back = "Назад к профилю" if locale=="ru" else "Back to profile"
                    page.get_by_role("button", name=f"{about} — {back}", exact=True).click()
                    admin = "Админ-панель" if locale=="ru" else "Admin panel"
                    page.get_by_role("button",name=admin,exact=False).click()
                    dialog = page.get_by_role("dialog",name=admin,exact=True)
                    button = dialog.get_by_role("button",name=("Вернуться в " if locale=="ru" else "Return to ")+brand["name"],exact=True)
                    expect(button).to_be_visible()
                    button.click()
                    page.close()
            finally:
                browser.close()
        assert not errors, errors
        print("PASS: configured brand in real HTML, PWA manifest, OpenAPI, login, About and admin in RU/EN")
    finally:
        cleanup_users()


if __name__ == "__main__":
    main()
