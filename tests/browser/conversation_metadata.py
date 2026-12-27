"""Rename real conversations, search metadata, and keep private catalog ACL."""
import os
import uuid

from playwright.sync_api import expect, sync_playwright

from tests.browser.support import chat_action, cleanup_users, sign_in
from tests.browser.support import account, api, call


def members(page):
    chat_action(page, "Профиль группы").click()
    page.get_by_text("Участники", exact=True).click()


def main():
    admin = call("/auth/login", json={"username": "admin", "password": os.environ["ADMIN_PASSWORD"]})["access_token"]
    alice, a, _ = account(admin)
    bob, b, bid = account(admin)
    slug = "edit-ui-" + uuid.uuid4().hex[:8]
    public = call("/channels/", a, json={"name": "Project alpha", "slug": slug, "visibility": "public"})["id"]
    private = call("/channels/", a, json={"name": "Confidential alpha", "slug": slug+"-private", "visibility": "private"})["id"]
    group = call("/chats/group", a, json={"name": "Ordinary alpha", "member_ids": [bid]})["id"]
    call(f"/channels/{public}/join", b)
    errors = []
    try:
        with sync_playwright() as pw:
            browser = pw.chromium.launch(executable_path=os.getenv("CHROMIUM_PATH"))
            try:
                first, second = sign_in(browser, alice, errors), sign_in(browser, bob, errors)
                for page in (first, second):
                    page.locator("aside").get_by_text("Project alpha", exact=False).first.click()
                members(first)
                first.get_by_role("button", name="Редактировать канал", exact=True).click()
                form = first.get_by_role("form", name="Редактировать канал")
                form.get_by_label("Название канала").fill("Revised project")
                form.get_by_label("Описание (необязательно)").fill("Quarterly milestone")
                form.get_by_role("button", name="Сохранить", exact=True).click()
                expect(first.get_by_role("dialog", name="Revised project")).to_be_visible()
                expect(second.get_by_title("К последнему сообщению")).to_have_text("Revised project")
                first.keyboard.press("Escape")
                # Private channels must not leak via name/description search.
                second.get_by_role("button", name="Каталог каналов", exact=True).click()
                search = second.get_by_role("searchbox", name="Поиск каналов...")
                search.fill("Confidential")
                expect(second.get_by_text("Каналы не найдены", exact=True)).to_be_visible()
                search.fill("Quarterly")
                expect(second.get_by_role("button", name=f"Открыть #{slug}", exact=True)).to_be_visible()
                search.fill("Project alpha")
                expect(second.get_by_text("Каналы не найдены", exact=True)).to_be_visible()
                second.get_by_role("region", name="Каналы", exact=True).get_by_role(
                    "button", name="Назад к чатам", exact=True
                ).click()

                first.locator("aside").get_by_text("Ordinary alpha", exact=True).click()
                members(first)
                first.get_by_role("button", name="Переименовать группу", exact=True).click()
                form = first.get_by_role("form", name="Переименовать группу")
                form.get_by_label("Название группы").fill("Ordinary revised")
                form.get_by_role("button", name="Сохранить", exact=True).click()
                expect(first.get_by_role("dialog", name="Ordinary revised")).to_be_visible()
                expect(second.locator("aside").get_by_text("Ordinary revised", exact=True)).to_be_visible()
                assert not errors, errors
                print("PASS: live channel and group renaming, metadata search and private channel isolation")
            finally:
                browser.close()
    finally:
        for chat in (public, private, group):
            api.delete(f"/chats/{chat}", headers={"Authorization": "Bearer " + a})
        cleanup_users()


if __name__ == "__main__":
    main()
