"""Personal categories and width through ordinary local browser operations."""
import os

from playwright.sync_api import expect, sync_playwright

from tests.browser.support import account, call, cleanup_users, sign_in
from tests.local.guard import require_local_qa


def categories_dialog(page):
    page.get_by_role("button", name="Создать", exact=True).click()
    page.get_by_role("dialog", name="Создать", exact=True).get_by_role(
        "button", name="Категории чатов"
    ).click()
    dialog = page.get_by_role("dialog", name="Категории чатов")
    expect(dialog.get_by_label("Новая категория")).to_be_visible()
    return dialog


def category(page, title):
    return page.get_by_role("region", name=title, exact=True)


def move_to(page, chat_id, title):
    row = page.locator(f'[data-chat-row="{chat_id}"]')
    if page.evaluate("matchMedia('(max-width:767px)').matches"):
        # The compact list intentionally hides its pointer action button;
        # use its real touch long-press gesture, not a forced click.
        touch = page.context.new_cdp_session(page)
        touch.send("Emulation.setTouchEmulationEnabled", {"enabled": True, "maxTouchPoints": 1})
        try:
            row.scroll_into_view_if_needed()
            box = row.locator("button").first.bounding_box()
            point = {"x": box["x"] + box["width"] / 2, "y": box["y"] + box["height"] / 2}
            touch.send("Input.dispatchTouchEvent", {"type": "touchStart", "touchPoints": [point]})
            page.wait_for_timeout(650)
            expect(page.get_by_role("dialog", name="Действия чата:", exact=False)).to_be_visible()
            touch.send("Input.dispatchTouchEvent", {"type": "touchEnd", "touchPoints": []})
        finally:
            touch.send("Emulation.setTouchEmulationEnabled", {"enabled": False})
            touch.detach()
    else:
        row.hover()
        row.get_by_role("button", name="Действия чата:", exact=False).click()
    page.get_by_role("button", name="Переместить в категорию", exact=True).click()
    page.get_by_role("dialog", name="Переместить в категорию").get_by_role(
        "button", name=title, exact=True
    ).click()
    expect(page.get_by_role("dialog", name="Переместить в категорию")).not_to_be_visible()


def main():
    require_local_qa(os.environ)
    admin = call("/auth/login", json={"username": "admin", "password": os.environ["ADMIN_PASSWORD"]})["access_token"]
    owner_name, owner, _ = account(admin)
    peer_name, peer, peer_id = account(admin)
    errors = []
    try:
        g1 = call("/chats/group", owner, json={"name": "Category group one", "member_ids": [peer_id]})["id"]
        g2 = call("/chats/group", owner, json={"name": "Category group two", "member_ids": [peer_id]})["id"]
        call(f"/chats/{g1}/messages", owner, json={"content": "Fixture"})
        call(f"/chats/{g2}/messages", owner, json={"content": "Fixture"})
        with sync_playwright() as pw:
            browser = pw.chromium.launch(executable_path=os.getenv("CHROMIUM_PATH"))
            page = sign_in(browser, owner_name, errors)
            expect(page.locator(f'[data-chat-row="{g1}"]')).to_be_visible()
            dialog = categories_dialog(page)
            for name in ("Work", "Home"):
                dialog.get_by_label("Новая категория").fill(name)
                dialog.get_by_role("button", name="Создать", exact=True).click()
                expect(dialog.get_by_text(name, exact=True)).to_be_visible()
            dialog.get_by_role("button", name="Поднять категорию Home").click()
            expect(dialog.locator("li").first).to_contain_text("Home")
            dialog.get_by_role("button", name="Закрыть", exact=True).click()
            move_to(page, g1, "Work")
            expect(category(page, "Work").locator(f'[data-chat-row="{g1}"]')).to_be_visible()
            row = page.locator(f'[data-chat-row="{g2}"]')
            row.locator('[draggable="true"]').drag_to(category(page, "Home"))
            expect(category(page, "Home").locator(f'[data-chat-row="{g2}"]')).to_be_visible()
            assert page.locator(f'[data-chat-row="{g2}"]').count() == 1

            other = sign_in(browser, owner_name, errors)
            expect(category(other, "Home").locator(f'[data-chat-row="{g2}"]')).to_be_visible()
            foreign = sign_in(browser, peer_name, errors)
            expect(foreign.locator(f'[data-chat-row="{g1}"]')).to_be_visible()
            expect(category(foreign, "Work")).to_have_count(0)

            splitter = page.get_by_role("separator", name="Ширина списка чатов")
            splitter.focus()
            splitter.press("End")
            expect(splitter).to_have_attribute("aria-valuenow", "480")
            width = round(page.locator("aside.sidebar").bounding_box()["width"])
            assert width == 480, width
            page.reload()
            expect(page.get_by_role("separator", name="Ширина списка чатов")).to_have_attribute("aria-valuenow", "480")
            assert round(other.locator("aside.sidebar").bounding_box()["width"]) == 320
            page.set_viewport_size({"width": 360, "height": 780})
            expect(page.get_by_role("separator", name="Ширина списка чатов")).to_have_count(0)
            assert round(page.locator("aside.sidebar").bounding_box()["width"]) == 360
            move_to(page, g1, "Без категории")
            expect(page.locator('[data-sidebar-section="groups"]').locator(f'[data-chat-row="{g1}"]')).to_be_visible()
            page.set_viewport_size({"width": 1280, "height": 800})
            expect(page.get_by_role("separator", name="Ширина списка чатов")).to_have_attribute("aria-valuenow", "480")
            dialog = categories_dialog(page)
            dialog.get_by_role("button", name="Удалить категорию Home").click()
            dialog.get_by_role("button", name="Удалить", exact=True).click()
            expect(dialog.get_by_text("Home", exact=True)).to_have_count(0)
            dialog.get_by_role("button", name="Закрыть", exact=True).click()
            expect(page.locator('[data-sidebar-section="groups"]').locator(f'[data-chat-row="{g2}"]')).to_be_visible()
            expect(category(other, "Home")).to_have_count(0)
            browser.close()
        assert not errors, errors
    finally:
        cleanup_users()


if __name__ == "__main__":
    main()
