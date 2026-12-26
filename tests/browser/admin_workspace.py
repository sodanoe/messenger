"""Full-screen admin on desktop/phone, keyboard return and retained chat draft."""
import os
import json
from pathlib import Path
import time

from playwright.sync_api import expect, sync_playwright

from tests.browser.support import WEB, account, call, cleanup_users


def main():
    admin = call("/auth/login", json={"username":"admin","password":os.environ["ADMIN_PASSWORD"]})["access_token"]
    _, a, aid = account(admin)
    cid = call("/chats/group", admin, json={"name":"Admin workspace QA","member_ids":[aid]})["id"]
    path = f"/chats/{cid}"
    mid = call(path + "/messages", a, json={"content":"Workspace return message"})["id"]
    errors = []
    def chat_state():
        return next(chat for chat in call("/chats/",admin,"GET")["chats"] if chat["id"] == cid)
    def wait_read(message_id):
        until = time.monotonic() + 10
        while time.monotonic() < until:
            if chat_state()["read_through"] == message_id:
                return
            time.sleep(.15)
        raise AssertionError(chat_state())
    try:
        with sync_playwright() as pw:
            browser = pw.chromium.launch(executable_path=os.getenv("CHROMIUM_PATH"))
            try:
                page = browser.new_page(viewport={"width":1280,"height":800})
                page.set_default_timeout(12000)
                page.on("pageerror", lambda e: errors.append(str(e)))
                page.goto(WEB)
                page.get_by_placeholder("admin").fill("admin")
                page.locator("input[type=password]").fill(os.environ["ADMIN_PASSWORD"])
                page.get_by_text("Войти",exact=True).click()
                page.locator("aside").get_by_text("Admin workspace QA",exact=True).click()
                editor = page.locator(".chat-area textarea").first
                editor.fill("Draft before admin")
                wait_read(mid)
                page.locator(f'[data-msg-id="{mid}"]').hover()
                page.locator(f'[data-msg-id="{mid}"]').get_by_title("Ответить в треде").click()
                page.get_by_role("button",name="Подписаться на тред").click()
                expect(page.get_by_role("button",name="Отписаться от треда")).to_be_visible()
                thread_editor = page.get_by_label("Ответ в треде")
                thread_editor.fill("Thread draft before admin")
                page.get_by_title("Профиль",exact=True).click()
                opener = page.get_by_role("button",name="Админ-панель",exact=False)
                opener.click()
                dialog = page.get_by_role("dialog",name="Админ-панель",exact=True)
                expect(dialog).to_be_visible()
                expect(dialog.get_by_role("region",name="Управление приглашениями")).to_be_visible()
                expect(editor).not_to_be_visible()
                assert page.locator("[inert]").count() == 1
                box = dialog.bounding_box()
                assert box["width"] >= 1278 and box["height"] >= 798, box
                back = dialog.get_by_role("button",name="Вернуться в "+json.loads(Path("frontend/src/branding.json").read_text())["name"],exact=True)
                expect(back).to_be_focused()
                incoming = call(path + "/messages", a, json={"content":"Arrived while admin open"})["id"]
                reply = call(path + "/messages", a, json={"content":"Reply while admin open","thread_root_id":mid})["id"]
                page.wait_for_timeout(1200)
                data = chat_state()
                assert data["read_through"] == mid and data["has_unread"], data
                followed = next(item for item in call("/threads/following",admin,"GET")["threads"] if item["root_id"] == mid)
                assert followed["unread_count"] == 1, followed
                page.keyboard.press("Shift+Tab")
                assert dialog.evaluate("el => el.contains(document.activeElement)")
                page.keyboard.press("Tab")
                expect(back).to_be_focused()
                dialog.get_by_role("button", name="Журнал", exact=True).click()
                audit = dialog.get_by_role("region", name="Журнал действий")
                expect(audit.get_by_role("article").first).to_contain_text("Приглашение создано")
                expect(audit.get_by_role("article").first).to_contain_text("UTC")
                invitation = call("/admin/invites", admin, json={"ttl_hours": 24})
                call(f"/admin/invites/{invitation['id']}/revoke", admin, "PATCH")
                audit.get_by_role("button", name="Обновить", exact=True).click()
                expect(audit.get_by_role("article").first).to_contain_text(f"Объект #{invitation['id']}")
                expect(audit.get_by_role("article").first).to_contain_text("Приглашение отозвано")
                expect(audit).not_to_contain_text(invitation["code"])
                if audit.get_by_text("Показать ещё", exact=True).is_visible():
                    audit.get_by_text("Показать ещё", exact=True).click()
                    expect(audit.get_by_role("article").nth(30)).to_be_visible()
                dialog.get_by_role("button",name="Пользователи",exact=True).click()
                expect(dialog.get_by_role("region",name="Управление пользователями")).to_be_visible()
                expect(dialog.locator(f'[data-account-id="{aid}"]')).to_be_visible()
                if os.getenv("QA_ADMIN_WORKSPACE_DESKTOP"):
                    page.screenshot(path=os.environ["QA_ADMIN_WORKSPACE_DESKTOP"])
                page.keyboard.press("Escape")
                expect(dialog).to_have_count(0)
                expect(opener).to_be_focused()
                expect(editor).to_have_value("Draft before admin")
                expect(page.locator(".chat-area")).to_be_visible()
                wait_read(incoming)
                expect(page.locator(f'[data-thread-message-id="{reply}"]')).to_be_visible()
                expect(thread_editor).to_have_value("Thread draft before admin")
                page.wait_for_timeout(500)
                followed = next(item for item in call("/threads/following",admin,"GET")["threads"] if item["root_id"] == mid)
                assert followed["unread_count"] == 0, followed
                page.get_by_role("button",name="Закрыть треды").click()

                # On a phone the same workspace occupies the entire viewport.
                page.set_viewport_size({"width":390,"height":844})
                page.locator(".chat-area").get_by_role("button",name="Назад к чатам",exact=True).click()
                # Back to conversations may preserve the profile screen, or the
                # button can be opened from the ordinary list.
                if not opener.is_visible():
                    page.get_by_title("Профиль",exact=True).click()
                opener.click()
                expect(dialog).to_be_visible()
                box = dialog.bounding_box()
                assert box["width"] >= 388 and box["height"] >= 842, box
                dialog.get_by_role("button", name="Журнал", exact=True).click()
                expect(audit.get_by_role("article").first).to_be_visible()
                assert audit.evaluate("el => el.scrollWidth <= el.clientWidth")
                dialog.get_by_role("button",name="Боты",exact=True).click()
                expect(dialog.get_by_role("region",name="Управление ботами")).to_be_visible()
                assert dialog.evaluate("el => el.scrollWidth <= el.clientWidth")
                expect(dialog.get_by_text("Загрузка...",exact=True)).to_have_count(0)
                if os.getenv("QA_ADMIN_WORKSPACE_MOBILE"):
                    page.screenshot(path=os.environ["QA_ADMIN_WORKSPACE_MOBILE"])
                back.click()
                expect(dialog).to_have_count(0)
                page.get_by_title("Профиль",exact=True).click()
                page.locator("aside").get_by_text("Admin workspace QA",exact=True).click()
                expect(editor).to_have_value("Draft before admin")
                # A valid message link/notification returns to the chat.
                page.set_viewport_size({"width":1280,"height":800})
                page.get_by_title("Профиль",exact=True).click()
                opener.click()
                expect(dialog).to_be_visible()
                page.evaluate("(hash) => location.hash = hash", f"#message/{cid}/{mid}")
                expect(dialog).to_have_count(0)
                expect(page.locator(f'[data-msg-id="{mid}"]')).to_be_visible()
                expect(editor).to_have_value("Draft before admin")
                assert not errors, errors
                print("PASS: full desktop/mobile admin, inert workspace, keyboard trap/return, retained draft and unread, authenticated message link exit")
            finally:
                browser.close()
    finally:
        call(path, admin, "DELETE")
        cleanup_users()


if __name__ == "__main__":
    main()
