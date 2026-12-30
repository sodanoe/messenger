"""Promote a colleague and leave a group without losing another device's role state."""
import os

from playwright.sync_api import expect, sync_playwright

from tests.browser.support import chat_action, cleanup_users, sign_in
from tests.browser.support import account, api, call


def open_members(page):
    chat_action(page, "Профиль группы").click()
    page.get_by_text("Участники", exact=True).click()
    return page.get_by_role("dialog", name="Group admin QA")


def main():
    admin = call("/auth/login", json={"username": "admin", "password": os.environ["ADMIN_PASSWORD"]})["access_token"]
    alice, a, aid = account(admin)
    bob, b, bid = account(admin)
    group = call("/chats/group", a, json={"name": "Group admin QA", "member_ids": [bid]})["id"]
    errors = []
    try:
        call(f"/chats/{group}/messages", a, json={"content": "history survives"})
        with sync_playwright() as pw:
            browser = pw.chromium.launch(executable_path=os.getenv("CHROMIUM_PATH"))
            try:
                first, second = sign_in(browser, alice, errors), sign_in(browser, bob, errors)
                for page in (first, second):
                    page.locator("aside").get_by_text("Group admin QA", exact=True).first.click()
                one, two = open_members(first), open_members(second)
                expect(two.get_by_role("button", name="Покинуть группу", exact=True)).to_be_visible()
                owner_delete = one.get_by_role("button", name="Удалить группу", exact=True)
                expect(owner_delete).to_be_visible()
                expect(two.get_by_role("button", name="Удалить группу", exact=True)).to_have_count(0)
                assert owner_delete.bounding_box()["y"] < one.get_by_text("Участники (", exact=False).bounding_box()["y"]
                confirmations = []
                first.once("dialog", lambda dialog: (confirmations.append(dialog.message), dialog.dismiss()))
                owner_delete.click()
                assert confirmations == ["Удалить группу необратимо?"]
                expect(one).to_be_visible()
                expect(two.get_by_label(f"Назначить администратором {alice}")).to_have_count(0)
                first.once("dialog", lambda dialog: dialog.accept())
                one.get_by_label(f"Назначить администратором {bob}").click()
                expect(one.get_by_label(f"Снять права администратора у {bob}")).to_be_visible()
                expect(two.get_by_role("region", name="Добавить сотрудников")).to_be_visible()
                expect(two.get_by_label(f"Снять права администратора у {bob}")).to_be_visible()
                first.once("dialog", lambda dialog: dialog.accept())
                one.get_by_role("button", name="Покинуть группу", exact=True).click()
                expect(first.locator("aside").get_by_text("Group admin QA", exact=True)).to_have_count(0)
                expect(two.get_by_label(f"Снять права администратора у {bob}")).to_have_count(0)
                expect(two.get_by_text("Назначьте другого администратора, чтобы покинуть группу.")).to_be_visible()
                expect(two.get_by_role("button", name="Покинуть группу", exact=True)).to_have_count(0)
                members = call(f"/chats/{group}/members", b, "GET")["members"]
                assert [(m["id"], m["role"]) for m in members] == [(bid, "admin")]
                assert not any(m["id"] == aid for m in members)
                second.keyboard.press("Escape")
                expect(second.locator("[data-msg-id]").filter(has_text="history survives")).to_be_visible()
                assert not errors, errors
                print("PASS: group role changed on both devices, administrator left, history retained, last admin guarded")
            finally:
                browser.close()
    finally:
        for token in (b, a):
            if api.delete(f"/chats/{group}", headers={"Authorization": "Bearer " + token}).status_code == 204:
                break
        cleanup_users()


if __name__ == "__main__":
    main()
