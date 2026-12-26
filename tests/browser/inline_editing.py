"""Real nested Markdown rendering plus in-place editing in timeline and threads."""
import os
from pathlib import Path

from playwright.sync_api import expect, sync_playwright

from tests.browser.support import account, api, call, cleanup_users, sign_in


def screenshot(page,name):
    folder=os.getenv("QA_STYLE_SCREENSHOTS")
    if folder:
        Path(folder).mkdir(parents=True,exist_ok=True)
        page.screenshot(path=str(Path(folder)/(name+".png")))


def main():
    admin=call("/auth/login",json={"username":"admin","password":os.environ["ADMIN_PASSWORD"]})["access_token"]
    alice,a,_=account(admin)
    bob,b,bid=account(admin)
    cid=call("/chats/group",a,json={"name":"Inline editing QA","member_ids":[bid]})["id"]
    path=f"/chats/{cid}"
    root=call(path+"/messages",a,json={"content":"Edit this message"})["id"]
    reply=call(path+"/messages",a,json={"content":"Edit this thread reply","thread_root_id":root})["id"]
    other=call(path+"/messages",b,json={"content":"Not yours"})["id"]
    styles=[["**","_","~~"],["**","~~","_"],["_","**","~~"],["_","~~","**"],["~~","_","**"],["~~","**","_"]]
    fixtures=[]
    for i,order in enumerate(styles):
        text=f"all styles {i}"
        raw="".join(order)+text+"".join(reversed(order))
        fixtures.append((call(path+"/messages",a,json={"content":raw})["id"],text))
    errors=[]
    dialogs=[]
    try:
        with sync_playwright() as pw:
            browser=pw.chromium.launch(executable_path=os.getenv("CHROMIUM_PATH"))
            try:
                page=sign_in(browser,alice,errors)
                peer=sign_in(browser,bob,errors)
                page.on("dialog",lambda dialog:(dialogs.append(dialog.type),dialog.dismiss()))
                for client in (page,peer):
                    client.locator("aside").get_by_text("Inline editing QA",exact=True).click()
                for mid,text in fixtures:
                    box=page.locator(f'[data-msg-id="{mid}"]')
                    for tag in ("strong","em","del"):
                        expect(box.locator(tag).filter(has_text=text).last).to_be_visible()
                main_input=page.locator('[data-composer="timeline"] textarea')
                main_input.fill("Separate unsent draft")
                row=page.locator(f'[data-msg-id="{root}"]')
                peer_row=peer.locator(f'[data-msg-id="{root}"]')

                def open_edit(box):
                    box.hover()
                    box.get_by_role("button",name="Действия с сообщением",exact=True).click()
                    page.get_by_role("button",name="Редактировать",exact=True).click()
                    editor=box.locator("[data-inline-editor]")
                    expect(editor).to_be_visible()
                    return editor

                editor=open_edit(row)
                field=editor.locator("textarea")
                expect(field).to_have_value("Edit this message")
                expect(main_input).to_have_value("Separate unsent draft")
                field.fill("Cancel this")
                field.press("Escape")
                expect(row.locator("[data-inline-editor]")).to_have_count(0)
                expect(row.get_by_text("Edit this message",exact=True)).to_be_visible()
                # Link button edits the existing destination and preserves title.
                editor=open_edit(row)
                field=editor.locator("textarea")
                source=f'**_~~[@{bob}](https://ya.ru/ "title")~~_**'
                field.fill(source)
                field.evaluate("(el,bob)=>{const a=el.value.indexOf('@'+bob);el.setSelectionRange(a,a+bob.length+1);}",bob)
                field.press("Control+k")
                assert field.evaluate("el=>el.value.slice(el.selectionStart,el.selectionEnd)")=="https://ya.ru/"
                field.press("Backspace")
                field.type("https://example.test/updated")
                expect(field).to_have_value(source.replace("https://ya.ru/","https://example.test/updated"))
                screenshot(page,"inline-edit-desktop")
                # Keep the draft and inline editor after a real failed HTTP mutation.
                pattern=f"**/chats/{cid}/messages/{root}"
                def fail(route):
                    if route.request.method=="PUT":
                        route.fulfill(status=503,content_type="application/json",body='{"detail":"retry test"}')
                    else:
                        route.continue_()
                page.route(pattern,fail)
                editor.get_by_role("button",name="Сохранить",exact=True).click()
                expect(editor.get_by_role("alert")).to_have_text("retry test")
                expect(field).to_have_value(source.replace("https://ya.ru/","https://example.test/updated"))
                expect(peer_row.get_by_text("Edit this message",exact=True)).to_be_visible()
                page.unroute(pattern)
                editor.get_by_role("button",name="Сохранить",exact=True).click()
                expect(editor).to_have_count(0)
                for target in (row,peer_row):
                    link=target.locator("strong em del a")
                    expect(link).to_have_attribute("href","https://example.test/updated")
                    expect(link).to_have_attribute("title","title")
                    expect(link).to_have_text("@"+bob)
                    expect(target.locator("[data-mention]")).to_have_count(0)
                expect(main_input).to_have_value("Separate unsent draft")
                messages=call(path+"/messages?scope=timeline&mark_read=false",a,"GET")["messages"]
                edited=next(m for m in messages if m["id"]==root)
                assert not edited.get("mentions"),edited
                # Other user's message has no edit action.
                page.locator(f'[data-msg-id="{other}"]').hover()
                page.locator(f'[data-msg-id="{other}"]').get_by_role("button",name="Действия с сообщением",exact=True).click()
                expect(page.get_by_role("button",name="Редактировать",exact=True)).to_have_count(0)
                page.keyboard.press("Escape")
                row.hover()
                row.get_by_title("Ответить в треде").click()
                panel=page.get_by_role("region",name="Треды")
                thread=panel.locator(f'[data-thread-message-id="{reply}"]')
                expect(thread).to_be_visible()
                page.set_viewport_size({"width":320,"height":780})
                editor=open_edit(thread)
                field=editor.locator("textarea")
                field.fill('[**_~~Thread link~~_**](https://example.test/ "thread title")')
                screenshot(page,"inline-edit-mobile")
                assert page.evaluate("document.documentElement.scrollWidth <= document.documentElement.clientWidth")
                editor.get_by_role("button",name="Сохранить",exact=True).click()
                expect(thread.locator("a strong em del")).to_have_text("Thread link")
                expect(thread.locator("a")).to_have_attribute("href","https://example.test/")
                assert not errors,errors
                assert not dialogs,dialogs
                print("PASS: six nesting orders, safe title and label, existing URL editing, inline desktop/mobile thread, cancel, HTTP failure retry, peer update, draft and mention isolation")
            finally:
                browser.close()
    finally:
        api.delete(path,headers={"Authorization":"Bearer "+a})
        cleanup_users()


if __name__=="__main__":
    main()
