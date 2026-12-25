"""Shared sticker ownership and mobile group navigation in real Chromium."""
import os
import re

from playwright.sync_api import expect, sync_playwright

from tests.browser.support import chat_action, sign_in
from tests.browser.support import account, api, call, photo, users


def exercise(browser, owner, peer, a, b, bid):
    errors = []
    group = call("/chats/group", a, json={"name":"Sticker ACL","member_ids":[bid]})["id"]
    emoji = call("/emojis/", a, data={"shortcode":"acl_sticker"}, files={"file":("acl.png",photo.getvalue(),"image/png")})
    try:
        first, second = sign_in(browser, owner, errors), sign_in(browser, peer, errors)
        for page in (first,second):
            page.locator("aside").get_by_text("Sticker ACL",exact=True).click()
            page.get_by_title("Эмодзи",exact=True).click()
            page.get_by_role("button",name="+ Управление стикерами").click()
            expect(page.get_by_text("acl_sticker",exact=True)).to_be_visible()
        expect(first.get_by_text("acl_sticker",exact=True).locator("..").get_by_title("Удалить",exact=True)).to_be_visible()
        expect(second.get_by_text("acl_sticker",exact=True).locator("..").get_by_title("Удалить",exact=True)).to_have_count(0)
        first.get_by_text("acl_sticker",exact=True).locator("..").get_by_title("Удалить",exact=True).click()
        expect(first.get_by_text("acl_sticker",exact=True)).to_have_count(0)
        # One entry point to group details remains accessible on a phone.
        second.locator(".chat-area").get_by_title("К последнему сообщению").click()
        second.set_viewport_size({"width":390,"height":844})
        expect(second.locator(".chat-area").get_by_text("Закрытая группа",exact=True)).to_be_visible()
        expect(second.get_by_title("Участники",exact=True)).to_have_count(0)
        chat_action(second, "Профиль группы").click()
        second.get_by_text("Участники",exact=True).click()
        expect(second.get_by_text(re.compile(r"Участники \("))).to_be_visible()
        expect(second.get_by_text(re.compile(re.escape(owner))).last).to_be_visible()
        assert second.evaluate("document.documentElement.scrollWidth <= document.documentElement.clientWidth")
        assert not errors, errors
        first.close()
        second.close()
        print("PASS: uploader-only sticker button, shared sticker read, mobile group info")
    finally:
        api.delete(f"/emojis/{emoji['id']}",headers={"Authorization":"Bearer "+a})
        call(f"/chats/{group}",a,"DELETE")


def main():
    admin=call("/auth/login",json={"username":"admin","password":os.environ["ADMIN_PASSWORD"]})["access_token"]
    owner,a,_=account(admin)
    peer,b,bid=account(admin)
    try:
        with sync_playwright() as pw:
            browser=pw.chromium.launch(executable_path=os.getenv("CHROMIUM_PATH"))
            try:
                exercise(browser,owner,peer,a,b,bid)
            finally:
                browser.close()
    finally:
        for token in users:
            api.delete("/users/me",headers={"Authorization":"Bearer "+token})
        api.close()


if __name__=="__main__":
    main()
