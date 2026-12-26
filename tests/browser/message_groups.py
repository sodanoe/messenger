"""Actual sender bands, row-only hover/actions, timestamp geometry and touch."""
import os
from pathlib import Path

from playwright.sync_api import expect, sync_playwright

from tests.browser.support import account, api, call, cleanup_users, settings, sign_in

def bg(row):
    return row.evaluate("el=>getComputedStyle(el).backgroundColor")


def rgb(row):
    return row.evaluate("""el=>{
      const c=document.createElement('canvas');c.width=c.height=1;
      const ctx=c.getContext('2d');ctx.fillStyle=getComputedStyle(el).backgroundColor;
      ctx.fillRect(0,0,1,1);return [...ctx.getImageData(0,0,1,1).data].slice(0,3);
    }""")


def screenshot(page,name):
    folder=os.getenv("QA_STYLE_SCREENSHOTS")
    if folder:
        Path(folder).mkdir(parents=True,exist_ok=True)
        page.screenshot(path=str(Path(folder)/(name+".png")))


def main():
    admin=call("/auth/login",json={"username":"admin","password":os.environ["ADMIN_PASSWORD"]})["access_token"]
    alice,a,_=account(admin)
    _,b,bid=account(admin)
    cid=call("/chats/group",a,json={"name":"Sender bands QA","member_ids":[bid]})["id"]
    path=f"/chats/{cid}"
    ids=[]
    for token,text in [(b,"Peer group first"),(b,"Peer continuation"),(a,"Own group first"),(a,"Own continuation"),(b,"Peer next group"),(b,"@"+alice+" attention")]:
        ids.append(call(path+"/messages",token,json={"content":text})["id"])
    call(path+"/messages",a,json={"content":"Thread first","thread_root_id":ids[0]})
    call(path+"/messages",a,json={"content":"Thread continuation","thread_root_id":ids[0]})
    errors=[]
    try:
        with sync_playwright() as pw:
            browser=pw.chromium.launch(executable_path=os.getenv("CHROMIUM_PATH"))
            try:
                page=sign_in(browser,alice,errors)
                page.set_viewport_size({"width":1366,"height":768})
                page.locator("aside").get_by_text("Sender bands QA",exact=True).click()
                rows=[page.locator(f'[data-msg-id="{mid}"]') for mid in ids]
                for i,row in enumerate(rows):
                    expect(row).to_have_attribute("data-sender-group-start", "true" if i in (0,2,4) else "false")
                expect(rows[-1]).to_have_attribute("data-mentioned","true")
                expect(page.get_by_text("Сегодня",exact=True).first).to_be_visible()
                for mode,name in [("light","Светлая"),("dark","Тёмная")]:
                    settings(page)
                    page.get_by_role("button",name=name,exact=True).click()
                    expect(page.locator("html")).to_have_attribute("data-theme",mode)
                    page.get_by_title("Профиль",exact=True).click()
                    page.locator(".chat-area header").first.hover() if page.locator(".chat-area header").count() else page.locator("aside").hover()
                    assert bg(rows[0])==bg(rows[1]) and bg(rows[2])==bg(rows[3])
                    assert bg(rows[4])==bg(rows[0]) and bg(rows[-1])!=bg(rows[4])
                    assert (sum(rgb(rows[2]))>sum(rgb(rows[0]))) if mode=="light" else (sum(rgb(rows[2]))<sum(rgb(rows[0])))
                    # Continuous blocks, not individual pill/card backgrounds.
                    first=rows[0].bounding_box()
                    second=rows[1].bounding_box()
                    assert abs(first["y"]+first["height"]-second["y"]) <= 1,(first,second)
                    time=rows[1].locator("time")
                    assert time.evaluate("el=>getComputedStyle(el).opacity")=="0"
                    before=rows[1].get_by_text("Peer continuation",exact=True).bounding_box()
                    initial=bg(rows[1])
                    stable=bg(rows[0])
                    rows[1].hover()
                    assert time.evaluate("el=>getComputedStyle(el).opacity")=="1"
                    assert bg(rows[1])!=initial and bg(rows[0])==stable
                    assert rows[1].get_by_text("Peer continuation",exact=True).bounding_box()==before
                    rail=rows[1].locator("[data-action-rail]")
                    expect(rail).to_be_visible()
                    rect=rail.bounding_box()
                    assert rect["x"] < second["x"]+110 and rect["y"]>=second["y"]+second["height"]-10,(rect,second)
                    expect(rows[0].locator("[data-action-rail]")).not_to_be_visible()
                    screenshot(page,"sender-groups-"+mode)
                    page.locator("aside").hover()
                    page.keyboard.press("Tab")
                    rows[1].focus()
                    expect(rows[1]).to_be_focused()
                    assert time.evaluate("el=>getComputedStyle(el).opacity")=="1"
                    expect(rail).to_be_visible()
                    page.locator("aside").click(position={"x":6,"y":6})
                rows[1].hover()
                rows[1].get_by_role("button",name="Добавить реакцию",exact=True).click()
                expect(page.get_by_role("dialog",name="Выбрать реакцию")).to_be_visible()
                page.keyboard.press("Escape")
                # Opening a thread keeps bands and continuation timing there too.
                rows[0].hover()
                rows[0].get_by_title("Ответить в треде",exact=True).click()
                panel=page.get_by_role("region",name="Треды")
                thread_first=panel.locator("[data-thread-message-id]").filter(has_text="Thread first")
                thread_next=panel.locator("[data-thread-message-id]").filter(has_text="Thread continuation")
                expect(thread_first).to_have_attribute("data-own","true")
                expect(thread_next).to_have_attribute("data-sender-group-start","false")
                assert bg(thread_first)==bg(thread_next)
                panel.get_by_role("button",name="Закрыть треды").click()
                page.set_viewport_size({"width":390,"height":844})
                rows[1].get_by_text("Peer continuation",exact=True).click()
                expect(rows[1]).to_have_attribute("data-time-visible","true")
                assert rows[1].locator("time").evaluate("el=>getComputedStyle(el).opacity")=="1"
                expect(rows[1].get_by_role("button",name="Действия с сообщением",exact=True)).to_be_visible()
                assert page.evaluate("document.documentElement.scrollWidth <= document.documentElement.clientWidth")
                screenshot(page,"sender-groups-mobile")
                assert not errors,errors
                print("PASS: contiguous author bands light/dark, recipient mention, per-row hover/focus/tap and near-text action rail without movement")
            finally:
                browser.close()
    finally:
        api.delete(path,headers={"Authorization":"Bearer "+a})
        cleanup_users()


if __name__=="__main__":
    main()
