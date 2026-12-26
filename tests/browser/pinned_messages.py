"""Shared pins appear across devices, including thread and mobile navigation."""
import os

from playwright.sync_api import expect, sync_playwright

from tests.browser.support import account, api, call, chat_action, cleanup_users, sign_in


def menu_action(page,row,name):
    row.hover()
    row.get_by_role("button",name="Действия с сообщением",exact=True).click()
    return page.get_by_role("dialog",name="Действия с сообщением",exact=True).get_by_role("button",name=name,exact=True)


def main():
    admin=call("/auth/login",json={"username":"admin","password":os.environ["ADMIN_PASSWORD"]})["access_token"]
    alice,a,_=account(admin)
    bob,b,bid=account(admin)
    cid=call("/chats/group",a,json={"name":"Pins QA","member_ids":[bid]})["id"]
    path=f"/chats/{cid}"
    root=call(path+"/messages",a,json={"content":"Pinned root QA"})["id"]
    reply=call(path+"/messages",b,json={"content":"Pinned reply QA","thread_root_id":root})["id"]
    errors=[]
    try:
        with sync_playwright() as pw:
            browser=pw.chromium.launch(executable_path=os.getenv("CHROMIUM_PATH"))
            try:
                first,second=sign_in(browser,alice,errors),sign_in(browser,bob,errors)
                for page in (first,second):
                    page.locator("aside").get_by_text("Pins QA",exact=True).click()
                second.get_by_role("button",name="Закреплённые сообщения",exact=True).click()
                panel=second.get_by_role("region",name="Закреплённые сообщения",exact=True)
                expect(panel.get_by_text("Закреплённых сообщений пока нет",exact=True)).to_be_visible()
                row=first.locator(f'[data-msg-id="{root}"]')
                menu_action(first,row,"Закрепить сообщение").click()
                expect(panel.get_by_text("Pinned root QA",exact=True)).to_be_visible()
                expect(panel.get_by_text(f"Закрепил(а): {alice}",exact=True)).to_be_visible()
                first.set_viewport_size({"width":390,"height":800})
                row.hover()
                row.get_by_title("Ответить в треде",exact=True).click()
                thread=first.locator(f'[data-thread-message-id="{reply}"]')
                menu_action(first,thread,"Закрепить сообщение").click()
                expect(panel.get_by_text("Pinned reply QA",exact=True)).to_be_visible()
                first.get_by_role("button",name="Закрыть треды",exact=True).click()
                chat_action(first,"Закреплённые сообщения").click()
                mobile=first.get_by_role("region",name="Закреплённые сообщения",exact=True)
                expect(mobile.get_by_text("Pinned reply QA",exact=True)).to_be_visible()
                mobile.get_by_role("button").filter(has_text="Pinned reply QA").click()
                expect(first.locator(f'[data-thread-message-id="{reply}"]')).to_be_visible()
                menu_action(first,first.locator(f'[data-thread-message-id="{reply}"]'),"Открепить сообщение").click()
                expect(panel.get_by_text("Pinned reply QA",exact=True)).to_have_count(0)
                expect(panel.get_by_text("Pinned root QA",exact=True)).to_be_visible()
                panel.get_by_role("button",name="Открепить сообщение",exact=True).click()
                expect(panel.get_by_text("Закреплённых сообщений пока нет",exact=True)).to_be_visible()
                assert not errors,errors
                print("PASS: shared pins, mobile list and thread jump, unpin across devices")
            finally:
                browser.close()
    finally:
        api.delete(path,headers={"Authorization":"Bearer "+a})
        cleanup_users()


if __name__=="__main__":
    main()
