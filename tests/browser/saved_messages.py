"""Saved message menus and private inbox are usable across devices and on phones."""
import os

from playwright.sync_api import expect, sync_playwright

from tests.browser.support import account, api, call, cleanup_users, sign_in


def menu_action(page, row, name):
    row.hover()
    row.get_by_role("button", name="Действия с сообщением", exact=True).click()
    return page.get_by_role("dialog", name="Действия с сообщением", exact=True).get_by_role("button", name=name, exact=True)


def main():
    admin = call("/auth/login", json={"username":"admin","password":os.environ["ADMIN_PASSWORD"]})["access_token"]
    alice, a, _ = account(admin)
    bob, b, bid = account(admin)
    cid = call("/chats/group", a, json={"name":"Saved QA","member_ids":[bid]})["id"]
    path = f"/chats/{cid}"
    root = call(path+"/messages", b, json={"content":"Keep this root"})["id"]
    reply = call(path+"/messages", b, json={"content":"Keep this reply","thread_root_id":root})["id"]
    errors = []
    try:
        with sync_playwright() as pw:
            browser = pw.chromium.launch(executable_path=os.getenv("CHROMIUM_PATH"))
            try:
                first, second, peer = sign_in(browser, alice, errors), sign_in(browser, alice, errors), sign_in(browser, bob, errors)
                for page in (second, peer):
                    page.get_by_role("button", name="Сохранённые", exact=True).click()
                    expect(page.get_by_text("Сохранённых сообщений пока нет", exact=True)).to_be_visible()
                first.locator("aside").get_by_text("Saved QA", exact=True).click()
                row = first.locator(f'[data-msg-id="{root}"]')
                menu_action(first, row, "Сохранить сообщение").click()
                inbox = second.get_by_role("region", name="Сохранённые сообщения", exact=True)
                expect(inbox.get_by_text("Keep this root", exact=True)).to_be_visible()
                expect(peer.get_by_text("Сохранённых сообщений пока нет", exact=True)).to_be_visible()
                expect(menu_action(first, row, "Убрать из сохранённых")).to_be_enabled()
                first.keyboard.press("Escape")
                row.hover()
                row.get_by_title("Ответить в треде", exact=True).click()
                thread = first.locator(f'[data-thread-message-id="{reply}"]')
                first.set_viewport_size({"width":390,"height":800})
                menu_action(first, thread, "Сохранить сообщение").click()
                expect(inbox.get_by_text("Keep this reply", exact=True)).to_be_visible()
                first.get_by_role("button", name="Закрыть треды", exact=True).click()
                first.locator(".chat-area").get_by_role("button", name="Назад к чатам", exact=True).click()
                first.get_by_role("button", name="Сохранённые", exact=True).click()
                mobile = first.get_by_role("region", name="Сохранённые сообщения", exact=True)
                expect(mobile.get_by_text("Keep this reply", exact=True)).to_be_visible()
                mobile.get_by_role("button").filter(has_text="Keep this reply").click()
                expect(first.locator(f'[data-thread-message-id="{reply}"]')).to_be_visible()
                # Sibling removal button removes only the bookmark without opening.
                root_row = inbox.get_by_text("Keep this root", exact=True).locator("xpath=../..")
                root_row.get_by_role("button", name="Убрать из сохранённых", exact=True).click()
                expect(inbox.get_by_text("Keep this root", exact=True)).to_have_count(0)
                expect(inbox.get_by_text("Keep this reply", exact=True)).to_be_visible()
                menu_action(first, first.locator(f'[data-thread-message-id="{reply}"]'), "Убрать из сохранённых").click()
                expect(second.get_by_text("Сохранённых сообщений пока нет", exact=True)).to_be_visible()
                assert not errors, errors
                print("PASS: saved menus, personal multi-device inbox, mobile thread navigation and removal")
            finally:
                browser.close()
    finally:
        api.delete(path, headers={"Authorization":"Bearer "+a})
        cleanup_users()


if __name__ == "__main__":
    main()
