"""Check newly unified navigation and main/thread editing on desktop and phone."""
import os

from playwright.sync_api import expect, sync_playwright

from tests.browser.support import chat_action, sign_in
from tests.browser.support import account, api, call, users


def exercise(browser, alice, bob, a, bid):
    errors=[]
    page=sign_in(browser,alice,errors)
    group=None
    try:
        # Group creation now navigates directly to the new closed chat.
        page.get_by_title("Поиск",exact=True).click()
        page.once("dialog",lambda dialog:dialog.accept("Refactor QA"))
        page.get_by_role("button",name="Создать закрытую группу").click()
        expect(page.get_by_title("К последнему сообщению")).to_have_text("Refactor QA")
        group=next(c["id"] for c in call("/chats/",a,"GET")["chats"] if c["name"]=="Refactor QA")
        chat_action(page, "Профиль группы").click()
        page.get_by_text("Участники", exact=True).click()
        dialog = page.get_by_role("dialog", name="Refactor QA")
        dialog.get_by_role("searchbox", name="Найти сотрудника...").fill(bob)
        add = dialog.get_by_role("button", name=f"Добавить пользователя {bob}", exact=True)
        add.click()
        expect(add).to_have_count(0)
        expect(dialog.get_by_text(bob, exact=True)).to_be_visible()
        assert any(member["id"] == bid for member in call(f"/chats/{group}/members", a, "GET")["members"])
        assert call("/contacts", a, "GET") == []
        page.keyboard.press("Escape")
        editor=page.locator(".chat-area textarea")
        editor.fill("before edit")
        editor.press("Enter")
        row=page.locator("[data-msg-id]").filter(has_text="before edit")
        expect(row).to_be_visible()
        mid = row.get_attribute("data-msg-id")
        row = page.locator(f'[data-msg-id="{mid}"]')
        row.hover()
        row.get_by_label("Действия с сообщением").click()
        expect(page.get_by_role("button",name="Редактировать",exact=True)).to_be_visible()
        page.get_by_role("button",name="Редактировать",exact=True).click()
        edit_form = row.locator('[data-inline-editor]')
        edit_form.locator("textarea").fill("after desktop edit")
        edit_form.get_by_role("button",name="Сохранить",exact=True).click()
        expect(page.locator("[data-msg-id]").filter(has_text="after desktop edit")).to_be_visible()

        page.set_viewport_size({"width":390,"height":844})
        row=page.locator(f'[data-msg-id="{mid}"]')
        row.hover()
        row.get_by_label("Действия с сообщением").click()
        page.get_by_role("button",name="Редактировать",exact=True).click()
        edit_form = row.locator('[data-inline-editor]')
        edit_form.locator("textarea").fill("after mobile edit")
        edit_form.get_by_role("button",name="Сохранить",exact=True).click()
        expect(page.locator("[data-msg-id]").filter(has_text="after mobile edit")).to_be_visible()
        chat_action(page, "Профиль группы").click()
        page.get_by_text("Участники",exact=True).click()
        expect(page.get_by_role("dialog",name="Refactor QA")).to_be_visible()
        page.keyboard.press("Escape")
        expect(page.get_by_role("dialog",name="Refactor QA")).to_have_count(0)
        assert page.evaluate("document.documentElement.scrollWidth <= document.documentElement.clientWidth")

        page.set_viewport_size({"width":1280,"height":800})
        page.get_by_title("Профиль",exact=True).click()
        expect(page.get_by_text("Избранное",exact=True)).to_have_count(0)
        expect(page.get_by_text("Редактировать профиль",exact=True)).to_be_visible()
        expect(page.get_by_role("button",name="Добавить фото",exact=True)).to_have_count(0)
        page.locator('[data-profile-section="editProfile"]').click()
        expect(page.get_by_role("button",name="Добавить фото",exact=True)).to_be_visible()
        page.get_by_role("button",name="Редактировать профиль — Назад к профилю",exact=True).click()
        page.get_by_title("Поиск",exact=True).click()
        page.get_by_placeholder("Поиск сотрудников...").fill(bob)
        page.get_by_role("button",name="Сообщения",exact=True).click()
        page.get_by_role("button",name="Люди",exact=True).click()
        page.locator("aside").get_by_text(bob,exact=True).first.click()
        page.get_by_role("button", name="Написать", exact=True).click()
        expect(page.get_by_text("Первое сообщение создаст диалог")).to_be_visible()
        assert not errors,errors
        print("PASS: group navigation, timeline editing desktop/mobile, profile and contact search")
        page.close()
    finally:
        if group is not None:
            call(f"/chats/{group}",a,"DELETE")


def main():
    admin=call("/auth/login",json={"username":"admin","password":os.environ["ADMIN_PASSWORD"]})["access_token"]
    alice,a,_=account(admin)
    bob,_,bid=account(admin)
    try:
        with sync_playwright() as pw:
            browser=pw.chromium.launch(executable_path=os.getenv("CHROMIUM_PATH"))
            try:
                exercise(browser,alice,bob,a,bid)
            finally:
                browser.close()
    finally:
        for token in users:
            api.delete("/users/me",headers={"Authorization":"Bearer "+token})
        api.close()


if __name__=="__main__":
    main()
