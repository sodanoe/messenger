"""A closed direct dialog is personal, reversible, and reopens on delivery."""
import os

from playwright.sync_api import expect, sync_playwright

from tests.browser.support import chat_action, cleanup_users, sign_in
from tests.browser.support import account, api, call


def close_dialog(page):
    chat_action(page, "Профиль пользователя").click()
    page.get_by_role("button", name="Закрыть диалог", exact=True).click()


def main():
    admin = call("/auth/login", json={"username": "admin", "password": os.environ["ADMIN_PASSWORD"]})["access_token"]
    alice, a, _ = account(admin)
    bob, b, bid = account(admin)
    call("/contacts", a, json={"username": bob})
    chat = call("/chats/direct", a, json={"user_id": bid})["id"]
    group = call("/chats/group", a, json={"name":"Keep current chat", "member_ids":[bid]})["id"]
    call(f"/chats/{chat}/messages", b, json={"content": "history retained"})
    errors = []
    try:
        with sync_playwright() as pw:
            browser = pw.chromium.launch(executable_path=os.getenv("CHROMIUM_PATH"))
            try:
                first, second = sign_in(browser, alice, errors), sign_in(browser, alice, errors)
                peer = sign_in(browser, bob, errors)
                first.locator("aside").get_by_text("Keep current chat",exact=True).click()
                second.locator("aside").get_by_text(bob,exact=True).click()
                expect(second.get_by_text("history retained",exact=True).last).to_be_visible()
                actions = first.get_by_role("button",name=f"Действия чата: {bob}",exact=True)
                actions.focus()
                actions.press("Enter")
                menu = first.get_by_role("dialog",name=f"Действия чата: {bob}",exact=True)
                expect(menu).to_be_visible()
                first.keyboard.press("Escape")
                expect(menu).to_have_count(0)
                expect(actions).to_be_focused()
                actions.focus()
                actions.press("Enter")
                menu.get_by_role("button",name="Добавить в избранное",exact=True).click()
                expect(first.get_by_role("region",name="Избранное").get_by_text(bob,exact=True)).to_be_visible()
                actions.focus()
                actions.press("Enter")
                menu.get_by_role("button",name="Отключить уведомления чата",exact=True).click()
                expect(first.locator(f'[data-chat-row="{chat}"] button[data-muted="true"]')).to_be_visible()
                actions.focus()
                actions.press("Enter")
                menu.get_by_role("button",name="Отметить непрочитанным",exact=True).click()
                expect(first.get_by_title("К последнему сообщению")).to_have_text("Keep current chat")
                expect(first.get_by_text("Чат отмечен непрочитанным",exact=True)).to_be_visible()
                assert next(item for item in call("/chats/",a,"GET")["chats"] if item["id"]==chat)["manual_unread_token"]
                actions.focus()
                actions.press("Enter")
                menu.get_by_role("button",name="Закрыть диалог",exact=True).click()
                expect(peer.locator("aside").get_by_text(alice, exact=True)).to_be_visible()
                for page in (first, second):
                    expect(page.locator("aside").get_by_text(bob, exact=True)).to_have_count(0)
                expect(first.get_by_title("К последнему сообщению")).to_have_text("Keep current chat")
                expect(second.get_by_title("К последнему сообщению")).to_have_count(0)
                expect(peer.locator("aside").get_by_text(alice, exact=True)).to_be_visible()

                first.reload()
                expect(first.locator("aside").get_by_text(bob, exact=True)).to_have_count(0)
                first.get_by_title("Поиск", exact=True).click()
                first.get_by_placeholder("Поиск сотрудников...").fill(bob)
                expect(first.get_by_text("Диалог закрыт", exact=True)).to_be_visible()
                first.locator("aside").get_by_text(bob, exact=True).first.click()
                expect(first.get_by_title("К последнему сообщению")).to_have_text(bob)
                expect(first.locator("[data-msg-id]").filter(has_text="history retained")).to_be_visible()
                expect(second.locator("aside").get_by_text(bob, exact=True)).to_be_visible()

                first.set_viewport_size({"width": 390, "height": 844})
                close_dialog(first)
                expect(first.locator("aside").get_by_text(bob, exact=True)).to_have_count(0)
                call(f"/chats/{chat}/messages", b, json={"content": "new message reopens"})
                for page in (first, second):
                    expect(page.locator("aside").get_by_text(bob, exact=True)).to_be_visible()
                first.locator("aside").get_by_text(bob, exact=True).click()
                expect(first.locator("[data-msg-id]").filter(has_text="history retained")).to_be_visible()
                expect(first.locator("[data-msg-id]").filter(has_text="new message reopens")).to_be_visible()
                first.locator(".chat-area").get_by_role("button",name="Назад к чатам",exact=True).click()
                actions = first.get_by_role("button",name=f"Действия чата: {bob}",exact=True)
                expect(actions).to_be_visible()
                actions.focus()
                actions.press("Enter")
                menu = first.get_by_role("dialog",name=f"Действия чата: {bob}",exact=True)
                expect(menu).to_be_visible()
                assert menu.get_attribute("aria-modal") == "true"
                expect(menu.get_by_role("button",name="Закрыть диалог",exact=True)).to_be_visible()
                menu.get_by_role("button",name="Закрыть диалог",exact=True).click()
                expect(first.locator("aside").get_by_text(bob,exact=True)).to_have_count(0)
                assert not errors, errors
                print("PASS: sidebar actions without opening chat, desktop and mobile, keyboard dismissal, favorite/mute, two devices, peer preserved and history reopens")
            finally:
                browser.close()
    finally:
        api.delete(f"/chats/{group}",headers={"Authorization":"Bearer "+a})
        cleanup_users()


if __name__ == "__main__":
    main()
