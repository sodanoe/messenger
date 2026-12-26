"""Actual cross-device temporary DND, including mentions and unread delivery."""
import os
from playwright.sync_api import expect, sync_playwright
from tests.browser.support import account, api, call, cleanup_users, sign_in
from tests.browser.notification_preferences import NOTIFICATIONS


def main():
    admin=call("/auth/login",json={"username":"admin","password":os.environ["ADMIN_PASSWORD"]})["access_token"]
    alice,a,_=account(admin)
    bob,b,bid=account(admin)
    cid=call("/chats/group",a,json={"name":"DND QA","member_ids":[bid]})["id"]
    errors=[]
    try:
        with sync_playwright() as pw:
            browser=pw.chromium.launch(executable_path=os.getenv("CHROMIUM_PATH"))
            try:
                first=sign_in(browser,alice,errors)
                second=sign_in(browser,alice,errors)
                for page in (first,second):
                    page.add_init_script("("+NOTIFICATIONS+")()")
                    page.reload()
                    page.get_by_title("Профиль",exact=True).wait_for()
                def settings(page):
                    page.get_by_title("Профиль",exact=True).click()
                    page.get_by_text("Настройки",exact=True).click()
                settings(first)
                settings(second)
                first.get_by_label("Включить «Не беспокоить» на",exact=True).select_option("30")
                for page in (first,second):
                    expect(page.get_by_text("Не беспокоить до",exact=False)).to_be_visible()
                    page.get_by_title("Профиль",exact=True).click()
                muted=call(f"/chats/{cid}/messages",b,json={"content":f"@{alice} during DND"})["id"]
                for page in (first,second):
                    expect(page.locator("aside").get_by_text("DND QA",exact=True)).to_be_visible()
                    page.wait_for_timeout(600)
                    assert page.evaluate("qaNotices.length")==0
                state=next(x for x in call("/chats/",a,"GET")["chats"] if x["id"]==cid)
                assert state["timeline_has_unread"]
                first.locator("aside").get_by_text("DND QA",exact=True).click()
                expect(first.locator(f'[data-msg-id="{muted}"]')).to_be_visible()
                second.set_viewport_size({"width":390,"height":844})
                settings(second)
                second.get_by_role("button",name="Выключить",exact=True).click()
                expect(second.get_by_text("Временный режим выключен",exact=True)).to_be_visible()
                settings(first)
                expect(first.get_by_text("Временный режим выключен",exact=True)).to_be_visible()
                first.get_by_title("Профиль",exact=True).click()
                call(f"/chats/{cid}/messages",b,json={"content":"After DND"})
                second.wait_for_function("qaNotices.length === 1")
                assert not errors,errors
                print("PASS: cross-device temporary DND, mention alert suppressed, unread delivery preserved, mobile disable restores notifications")
            finally:
                browser.close()
    finally:
        api.delete(f"/chats/{cid}",headers={"Authorization":"Bearer "+a})
        cleanup_users()


if __name__=="__main__":
    main()
