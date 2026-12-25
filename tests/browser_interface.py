"""Run with python -m tests.browser_interface on an isolated local stack."""

import os

from playwright.sync_api import expect, sync_playwright

from tests.browser_smoke import WEB, account, api, call, photo, user_password, users


def sign_in(browser, username, errors):
    page = browser.new_page(viewport={"width": 1280, "height": 800})
    page.set_default_timeout(12000)
    page.on("pageerror", lambda e: errors.append(str(e)))
    page.goto(WEB)
    page.get_by_placeholder("admin").fill(username)
    page.locator('input[type="password"]').fill(user_password)
    page.get_by_text("Войти", exact=True).click()
    page.get_by_title("Профиль", exact=True).wait_for()
    return page


def bottom(page):
    page.wait_for_function("""() => {
        const box = document.querySelector('[data-message-scroll]');
        return box?.dataset.loaded > 0 && box.scrollHeight - box.clientHeight - box.scrollTop < 2;
    }""")


def exercise(browser, alice, bob):
    errors = []
    first = sign_in(browser, alice, errors)
    second = sign_in(browser, bob, errors)
    sidebar = first.locator("aside")
    title = first.get_by_title("К последнему сообщению")
    editor = first.locator("textarea")
    sidebar.get_by_text(bob, exact=True).click()
    expect(editor).to_be_focused()
    first.locator(".chat-area").get_by_text("в сети", exact=True).wait_for()
    editor.fill("live receipt")
    editor.press("Enter")
    receipt = first.locator("[data-msg-id]").filter(has_text="live receipt")
    receipt.locator('[data-read="false"]').wait_for()
    second.locator("aside").get_by_text(alice, exact=True).click()
    receipt.locator('[data-read="true"]').wait_for()
    second.close()
    first.locator(".chat-area").get_by_text("не в сети", exact=True).wait_for()
    first.reload()
    sidebar.get_by_text(bob, exact=True).click()
    receipt.locator('[data-read="true"]').wait_for()
    first.get_by_title("Профиль пользователя").click()
    first.get_by_label("Открыть фото").first.click()
    first.locator("dialog img").wait_for()
    first.keyboard.press("Escape")
    first.get_by_title("Закрыть (Esc)").click()
    print("Focus, live and persisted receipt, presence and private photo passed")

    group = sidebar.get_by_text("Gallery QA", exact=True)
    group.click()
    expect(editor).to_be_focused()
    first.locator("[data-msg-id] img[alt=photo]").last.wait_for()
    bottom(first)
    editor.fill("черновик")
    first.set_viewport_size({"width": 1024, "height": 609})
    first.wait_for_timeout(350)
    bottom(first)
    box = first.locator("[data-message-scroll]")
    for button in (title, group):
        box.evaluate("el=>el.scrollTop=el.scrollTop-900")
        first.get_by_role("button", name="Вниз ↓").wait_for()
        button.click()
        bottom(first)
        expect(editor).to_have_value("черновик")
        expect(editor).to_be_focused()
    print("Bottom alignment, repeated header and sidebar selection passed")

    first.get_by_title("Поиск по сообщениям", exact=True).click()
    query = first.get_by_placeholder("Поиск по сообщениям...")
    query.fill("тест+[1]")
    hit = first.locator('mark[data-selected="true"]')
    expect(hit).to_have_text(["ТЕСТ+[1]", "тест+[1]"])
    query.press("Enter")
    expect(hit).to_have_text("тест+[1]")
    query.press("Shift+Enter")
    expect(hit).to_have_count(2)
    query.press("Escape")
    expect(first.locator("mark")).to_have_count(0)
    expect(editor).to_be_focused()
    title.click()
    bottom(first)
    first.get_by_title("Профиль группы").click()
    first.get_by_text("Без звука", exact=True).click()
    first.get_by_text("Включить", exact=True).click()
    cells = first.get_by_label("Открыть фото")
    expect(cells).to_have_count(100)
    first.get_by_text("Показать ещё", exact=True).click()
    expect(cells).to_have_count(101)
    cells.first.click()
    viewer = first.locator("dialog")
    viewer.locator("img").wait_for()
    first.keyboard.press("ArrowRight")
    expect(viewer).to_contain_text("2 / 101")
    first.keyboard.press("Escape")
    expect(viewer).to_have_count(0)
    first.get_by_text("Участники", exact=True).click()
    first.get_by_label("Добавить фото группы").wait_for(state="attached")
    first.keyboard.press("Escape")
    print("Literal search, keyboard navigation, group gallery and members passed")

    first.get_by_title("Профиль", exact=True).click()
    first.get_by_text("Настройки", exact=True).click()
    first.get_by_label("Язык", exact=True).select_option("en")
    expect(first.locator("html")).to_have_attribute("lang", "en")
    first.get_by_title("Group info").wait_for()
    expect(editor).to_have_value("черновик")
    expect(editor).to_have_attribute("placeholder", "Message…")
    first.reload()
    group.click()
    first.get_by_title("Group info").wait_for()
    first.get_by_title("Profile", exact=True).click()
    first.get_by_text("Settings", exact=True).click()
    first.get_by_label("Language", exact=True).select_option("ru")
    first.get_by_title("Профиль группы").wait_for()
    assert not errors, errors
    print("Live and persisted locale switch passed")


def main():
    admin = call(
        "/auth/login",
        json=dict(
            username=os.getenv("ADMIN_USERNAME", "admin"),
            password=os.environ["ADMIN_PASSWORD"],
        ),
    )["access_token"]
    chats = []
    try:
        alice, a, _ = account(admin)
        bob, b, bid = account(admin)
        call("/contacts", a, json={"username": bob})
        cid = call("/chats/direct", a, json={"user_id": bid})["id"]
        chats.append(cid)
        gid = call("/chats/group", a, json={"name": "Gallery QA", "member_ids": [bid]})[
            "id"
        ]
        chats.append(gid)
        image = call(
            "/media/upload",
            b,
            files={"file": ("sample.png", photo.getvalue(), "image/png")},
        )["id"]
        call(f"/chats/{cid}/messages", b, json={"media_id": image})
        for i in range(101):
            text = {99: "ТЕСТ+[1] и тест+[1]", 100: "тест+[1]"}.get(i, str(i))
            call(f"/chats/{gid}/messages", b, json={"media_id": image, "content": text})
        with sync_playwright() as pw:
            browser = pw.chromium.launch(executable_path=os.getenv("CHROMIUM_PATH"))
            try:
                exercise(browser, alice, bob)
            finally:
                browser.close()
    finally:
        for cid in chats:
            call(f"/chats/{cid}", a, "DELETE")
        for token in users:
            api.delete("/users/me", headers={"Authorization": "Bearer " + token})
        api.close()


if __name__ == "__main__":
    main()
