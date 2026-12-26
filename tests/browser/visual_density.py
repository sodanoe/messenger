"""Readable wide-screen message flow, preserved touch composition and keyboard focus."""
import os
from pathlib import Path

from playwright.sync_api import expect, sync_playwright

from tests.browser.support import account, api, call, cleanup_users, sign_in


def screenshot(page, name):
    folder = os.getenv("QA_STYLE_SCREENSHOTS")
    if folder:
        Path(folder).mkdir(parents=True, exist_ok=True)
        page.screenshot(path=str(Path(folder) / (name + ".png")))


def main():
    admin = call("/auth/login", json={"username": "admin", "password": os.environ["ADMIN_PASSWORD"]})["access_token"]
    alice, a, _ = account(admin)
    _, b, bid = account(admin)
    group = call("/chats/group", a, json={"name": "Visual density", "member_ids": [bid]})["id"]
    path = f"/chats/{group}/messages"
    body = "Wide-screen message readability. " * 22
    message = call(path, b, json={"content": body.strip()})
    code = "const value = " + "1234567890" * 22 + ";"
    coded = call(path, a, json={"content": "Code example\n```js\n" + code + "\n```"})
    call(path, b, json={"content": "Thread reply", "thread_root_id": message["id"]})
    errors = []
    try:
        with sync_playwright() as pw:
            browser = pw.chromium.launch(executable_path=os.getenv("CHROMIUM_PATH"))
            try:
                page = sign_in(browser, alice, errors)
                page.set_viewport_size({"width": 1920, "height": 1080})
                page.locator("aside").get_by_text("Visual density", exact=True).first.click()
                row = page.locator(f'[data-msg-id="{message["id"]}"]')
                text = row.get_by_text(body.strip(), exact=True)
                expect(text).to_be_visible()
                stats = text.evaluate("""el => {
                  const style = getComputedStyle(el);
                  const box=el.getBoundingClientRect();
                  const ruler=document.createElement('span');
                  ruler.style.cssText='position:absolute;visibility:hidden;width:72ch;font:inherit';
                  el.append(ruler); const max=ruler.getBoundingClientRect().width; ruler.remove();
                  return {width:box.width,max,row:el.closest('[data-msg-id]').getBoundingClientRect().width,
                    line:parseFloat(style.lineHeight),font:parseFloat(style.fontSize)};
                }""")
                assert stats["width"] <= stats["max"]+2, stats
                assert stats["row"] > stats["width"]*1.35, stats
                assert stats["line"]/stats["font"] >= 1.49, stats
                code_row = page.locator(f'[data-msg-id="{coded["id"]}"]')
                expect(code_row).to_be_visible()
                expect(code_row.get_by_text(code, exact=False)).to_be_visible()
                assert page.evaluate("document.documentElement.scrollWidth <= document.documentElement.clientWidth")
                focus = page.get_by_title("Профиль", exact=True)
                focus.focus()
                page.keyboard.press("Tab")
                assert page.evaluate("document.activeElement?.matches(':focus-visible')")
                assert page.evaluate("parseFloat(getComputedStyle(document.activeElement).outlineWidth)") >= 2
                screenshot(page, "density-desktop")
                row.hover()
                row.hover()
                row.get_by_title("Ответить в треде").click()
                expect(page.get_by_role("region", name="Треды").get_by_text("Thread reply", exact=True)).to_be_visible()
                screenshot(page, "density-thread")
                page.get_by_role("button", name="Закрыть треды", exact=True).click()
                for width in (320, 390):
                    page.set_viewport_size({"width": width, "height": 844})
                    assert page.evaluate("document.documentElement.scrollWidth <= document.documentElement.clientWidth")
                    box = text.bounding_box()
                    assert box and 0 <= box["x"] and box["x"]+box["width"] <= width+1, box
                    expect(page.locator("textarea")).to_be_visible()
                page.locator("textarea").fill("Mobile visual density test")
                page.get_by_role("button", name="Отправить", exact=True).click()
                expect(page.locator("[data-msg-id]").filter(has_text="Mobile visual density test")).to_be_visible()
                screenshot(page, "density-mobile")
                assert not errors, errors
                print("PASS: capped prose at wide screen, full row controls, long code, keyboard focus, mobile composition and thread", stats)
            finally:
                browser.close()
    finally:
        api.delete(f"/chats/{group}", headers={"Authorization": "Bearer " + a})
        cleanup_users()


if __name__ == "__main__":
    main()
