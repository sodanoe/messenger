"""Actual daily quiet hours across devices, mobile settings and delivery."""
from datetime import datetime, timezone
import os

from playwright.sync_api import expect, sync_playwright
from tests.browser.support import account, api, call, cleanup_users, sign_in
from tests.browser.notification_preferences import NOTIFICATIONS


def minutes(value):
    return f"{(value % 1440)//60:02d}:{value%60:02d}"


def main():
    admin=call("/auth/login",json={"username":"admin","password":os.environ["ADMIN_PASSWORD"]})["access_token"]
    alice,a,_=account(admin)
    bob,b,bid=account(admin)
    cid=call("/chats/group",a,json={"name":"Daily DND QA","member_ids":[bid]})["id"]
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
                now=datetime.now(timezone.utc)
                current=now.hour*60+now.minute
                first.get_by_role("switch",name="Тихие часы каждый день",exact=True).click()
                first.get_by_label("Начало тихих часов",exact=True).fill(minutes(current-60))
                first.get_by_label("Конец тихих часов",exact=True).fill(minutes(current+60))
                first.get_by_label("Часовой пояс",exact=True).fill("UTC")
                first.get_by_role("button",name="Сохранить расписание",exact=True).click()
                for page in (first,second):
                    expect(page.get_by_text("Тихие часы сейчас активны",exact=True)).to_be_visible()
                    page.get_by_title("Профиль",exact=True).click()
                msg=call(f"/chats/{cid}/messages",b,json={"content":f"@{alice} during quiet hours"})["id"]
                for page in (first,second):
                    expect(page.locator("aside").get_by_text("Daily DND QA",exact=True)).to_be_visible()
                    page.wait_for_timeout(600)
                    assert page.evaluate("qaNotices.length")==0
                state=next(x for x in call("/chats/",a,"GET")["chats"] if x["id"]==cid)
                assert state["timeline_has_unread"]
                first.locator("aside").get_by_text("Daily DND QA",exact=True).click()
                expect(first.locator(f'[data-msg-id="{msg}"]')).to_be_visible()
                second.set_viewport_size({"width":390,"height":844})
                settings(second)
                expect(second.get_by_label("Часовой пояс",exact=True)).to_have_value("UTC")
                second.get_by_role("switch",name="Тихие часы каждый день",exact=True).click()
                # Draft toggle alone cannot disable the stored schedule.
                assert call("/users/me/dnd",a,"GET")["dnd_schedule"] is not None
                second.get_by_role("button",name="Отключить расписание",exact=True).click()
                expect(second.get_by_text("Расписание выключено",exact=True)).to_be_visible()
                settings(first)
                expect(first.get_by_text("Расписание выключено",exact=True)).to_be_visible()
                first.get_by_title("Профиль",exact=True).click()
                call(f"/chats/{cid}/messages",b,json={"content":"After quiet hours"})
                second.wait_for_function("qaNotices.length === 1")
                assert not errors,errors
                print("PASS: cross-device daily DND in selected zone, mobile disable, notifications and unread delivery")
            finally:
                browser.close()
    finally:
        api.delete(f"/chats/{cid}",headers={"Authorization":"Bearer "+a})
        cleanup_users()


if __name__=="__main__":
    main()
