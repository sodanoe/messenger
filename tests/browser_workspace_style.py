"""Both layouts retain the same conversations, state and interaction semantics."""
import os
from pathlib import Path
import uuid

from playwright.sync_api import expect, sync_playwright

from tests.browser_interface import sign_in
from tests.browser_smoke import account, api, call, photo, users


def settings(page):
    page.get_by_title("Профиль", exact=True).click()
    page.get_by_role("button", name="Настройки", exact=False).first.click()


def anchor(page):
    return page.evaluate("""() => {
      const box = document.querySelector('[data-message-scroll]');
      const top = box.getBoundingClientRect().top;
      const row = [...box.querySelectorAll('[data-msg-id]')].find(el => el.getBoundingClientRect().bottom > top + 1);
      return row && {id:row.dataset.msgId, delta:row.getBoundingClientRect().top-top};
    }""")


def screenshot(page, name):
    directory = os.getenv("QA_STYLE_SCREENSHOTS")
    if directory:
        Path(directory).mkdir(parents=True, exist_ok=True)
        page.screenshot(path=str(Path(directory) / (name + ".png")))


def main():
    admin = call("/auth/login", json={"username": "admin", "password": os.environ["ADMIN_PASSWORD"]})["access_token"]
    alice, a, _ = account(admin)
    bob, b, bid = account(admin)
    names = {alice: a, bob: b}
    group = call("/chats/group", a, json={"name": "Design review", "member_ids": [bid]})["id"]
    channel = call("/channels/", a, json={"name": "Engineering", "slug": "style-" + uuid.uuid4().hex[:8],
                                        "description": "Workspace navigation", "visibility": "public"})["id"]
    call("/contacts", a, json={"username": bob})
    call("/chats/direct", a, json={"user_id": bid})
    call("/users/me/avatar", b, files={"file": ("avatar.png", photo.getvalue(), "image/png")})
    path = f"/chats/{group}/messages"
    for i in range(90):
        call(path, names[alice if i % 2 == 0 else bob], json={"content": f"Message {i} — project update"})
    continued = call(path, b, json={"content": "A second consecutive update."})
    own = call(path, a, json={"content": "Ready to review the next build."})
    image = call("/media/upload", b, files={"file": ("review.png", photo.getvalue(), "image/png")})
    peer = call(path, b, json={"content": "Here is the draft for the team.", "media_id": image["id"]})
    call(path, a, json={"content": "Thanks, looks good!", "thread_root_id": peer["id"]})
    thread_continued = call(path, a, json={"content": "Second thread reply.", "thread_root_id": peer["id"]})
    errors = []
    try:
        with sync_playwright() as pw:
            browser = pw.chromium.launch(executable_path=os.getenv("CHROMIUM_PATH"))
            try:
                page = sign_in(browser, alice, errors)
                page.locator("aside").get_by_text("Design review", exact=True).first.click()
                own_row = page.locator(f'[data-msg-id="{own["id"]}"]')
                peer_row = page.locator(f'[data-msg-id="{peer["id"]}"]')
                expect(peer_row).to_be_visible()
                assert page.get_attribute("html", "data-interface-style") is None
                assert own_row.locator("img[alt='Аватар']").count() == 0
                screenshot(page, "classic")
                page.locator("[data-message-scroll]").evaluate("el => el.scrollTop -= 350")
                page.wait_for_timeout(300)
                before = anchor(page)
                assert before
                settings(page)
                page.get_by_role("button", name="Рабочий", exact=False).click()
                expect(page.locator("html")).to_have_attribute("data-interface-style", "workspace")
                page.wait_for_timeout(400)
                after = page.locator(f'[data-msg-id="{before["id"]}"]')
                expect(after).to_be_visible()
                delta = after.evaluate("""el => el.getBoundingClientRect().top -
                    document.querySelector('[data-message-scroll]').getBoundingClientRect().top""")
                assert abs(delta - before["delta"]) < 40, (before, delta)
                page.get_by_title("Профиль", exact=True).click()
                page.get_by_role("region", name="Личные диалоги").wait_for()
                page.get_by_role("region", name="Каналы").wait_for()
                page.get_by_title("К последнему сообщению").click()
                expect(peer_row).to_be_visible()
                expect(peer_row.get_by_alt_text("Аватар")).to_be_visible()
                expect(peer_row.get_by_alt_text("photo", exact=True)).to_be_visible()
                assert abs(own_row.bounding_box()["x"] - peer_row.bounding_box()["x"]) < 3
                assert own_row.get_by_text(alice, exact=True).is_visible()
                assert peer_row.get_by_text(bob, exact=True).is_visible()
                continuation = page.locator(f'[data-msg-id="{continued["id"]}"]')
                expect(continuation).to_have_attribute("data-sender-group-start", "false")
                expect(continuation.get_by_alt_text("Аватар")).to_have_count(0)
                expect(continuation.get_by_text(bob, exact=True)).to_have_count(0)
                expect(continuation.locator("time")).to_be_visible()
                expect(peer_row).to_have_attribute("data-sender-group-start", "true")
                screenshot(page, "workspace")
                peer_row.get_by_title("Ответить в треде").click()
                expect(page.get_by_role("region", name="Треды").get_by_text("Thanks, looks good!", exact=True)).to_be_visible()
                expect(page.locator(f'[data-thread-message-id="{thread_continued["id"]}"]')).to_have_attribute("data-sender-group-start", "false")
                page.get_by_role("button", name="Закрыть треды", exact=True).click()

                settings(page)
                page.get_by_role("button", name="Тёмная", exact=True).click()
                expect(page.locator("html")).to_have_attribute("data-theme", "dark")
                expect(page.locator("html")).to_have_attribute("data-interface-style", "workspace")
                page.get_by_role("button", name="Классический", exact=False).click()
                expect(page.locator("html")).not_to_have_attribute("data-interface-style", "workspace")
                expect(page.locator("html")).to_have_attribute("data-theme", "dark")
                expect(peer_row.get_by_alt_text("Аватар")).to_have_count(0)
                page.get_by_role("button", name="Рабочий", exact=False).click()
                page.reload()
                expect(page.locator("html")).to_have_attribute("data-interface-style", "workspace")
                expect(page.locator("html")).to_have_attribute("data-theme", "dark")
                page.set_viewport_size({"width": 390, "height": 844})
                page.locator("aside").get_by_text("Design review", exact=True).first.click()
                expect(peer_row).to_be_visible()
                expect(peer_row.get_by_alt_text("photo", exact=True)).to_be_visible()
                assert page.evaluate("document.documentElement.scrollWidth <= document.documentElement.clientWidth")
                screenshot(page, "workspace-mobile")
                page.locator("textarea").fill("Mobile workspace message")
                page.get_by_role("button", name="Отправить", exact=True).click()
                expect(page.locator("[data-msg-id]").filter(has_text="Mobile workspace message")).to_be_visible()
                assert not errors, errors
                print("PASS: classic/workspace layout, preserved scroll anchor, roster avatars, thread, theme independence, mobile, persistence")
            finally:
                browser.close()
    finally:
        for chat in (group, channel):
            api.delete(f"/chats/{chat}", headers={"Authorization": "Bearer " + a})
        for token in users:
            api.delete("/users/me", headers={"Authorization": "Bearer " + token})
        api.close()


if __name__ == "__main__":
    main()
