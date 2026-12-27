"""One chat header, shared persisted toolbar preference, and actual workspace contrast."""
import os
from pathlib import Path
from uuid import uuid4

from playwright.sync_api import expect, sync_playwright

from tests.browser.appearance_accents import ACCENTS, verify_colors
from tests.browser.profile_navigation import audit
from tests.browser.support import WEB, account, call, chat_action, cleanup_users, user_password
from tests.browser.video_layout import mention_contrast, open_settings
from tests.local.guard import require_local_qa

CHAT = "Chat header and editor QA — long conversation name"
ACTIONS = ("Поиск по сообщениям", "Закреплённые сообщения", "Треды", "Действия чата")
EN_ACTIONS = ("Search messages", "Pinned messages", "Threads", "Conversation actions")


def shot(page,label,part):
    if directory:=os.getenv("MESSENGER_QA_RESULTS"):
        page.screenshot(path=str(Path(directory)/f"chat-polish-{label}-{part}.png"),scale="css")


def login(page,user):
    page.get_by_placeholder("admin").fill(user)
    page.locator("input[type=password]").fill(user_password)
    page.get_by_role("button",name="Войти",exact=True).click()
    expect(page.get_by_title("Профиль",exact=True)).to_be_visible()


def open_chat(page):
    name=page.locator("aside").get_by_text(CHAT,exact=True)
    name.wait_for(state="attached")
    if name.is_visible():
        name.click()
    expect(page.locator('[data-chat-actions="ready"]')).to_be_visible()
    expect(page.locator('[data-composer="timeline"]')).to_be_visible()


def header(page,locale="ru"):
    controls=page.locator('[data-chat-actions="ready"]')
    expect(controls.locator("button")).to_have_count(4)
    assert page.evaluate("document.documentElement.scrollWidth <= document.documentElement.clientWidth")
    for name in ACTIONS if locale=="ru" else EN_ACTIONS:
        expect(controls.get_by_role("button",name=name,exact=True)).to_be_visible()
    assert controls.evaluate("""el=> {
        const r=el.getBoundingClientRect(),h=el.parentElement.getBoundingClientRect();
        return r.right<=h.right&&r.left>=h.left&&[...el.children].every(b=>{
           const x=b.getBoundingClientRect();return x.left>=r.left&&x.right<=r.right+1&&x.width>=30&&x.height>=30;
        });
    }""")
    return controls


def preference(scope,opened,locale="ru"):
    label="Форматирование текста" if locale=="ru" else "Text formatting"
    button=scope.get_by_role("button",name=label,exact=True)
    expect(button).to_have_attribute("aria-expanded",str(opened).lower())
    toolbar=scope.locator(f'[id="{button.get_attribute("aria-controls")}"]')
    if opened:
        expect(toolbar).to_be_visible()
    else:
        expect(toolbar).to_be_hidden()
    return button,toolbar


def row_colors(row):
    # Actual computed background and foreground compositing on the selected
    # palette, including text, secondary time and accent/focus boundary.
    return row.evaluate("""el=>{
      const c=document.createElement('canvas');c.width=c.height=1;
      const ctx=c.getContext('2d',{willReadFrequently:true});
      const pixel=(...colors)=>{ctx.clearRect(0,0,1,1);
        for(const color of colors){ctx.fillStyle=color;ctx.fillRect(0,0,1,1);}
        return [...ctx.getImageData(0,0,1,1).data].slice(0,3);};
      const l=rgb=>rgb.map(v=>v/255).map(v=>v<=.04045?v/12.92:((v+.055)/1.055)**2.4)
        .reduce((s,v,i)=>s+v*[.2126,.7152,.0722][i],0);
      const style=getComputedStyle(el),bg=pixel(style.backgroundColor);
      const ratio=color=>{const a=l(bg),b=l(pixel(style.backgroundColor,color));
        return (Math.max(a,b)+.05)/(Math.min(a,b)+.05);};
      return {bg,primary:ratio(style.getPropertyValue('--text')),secondary:ratio(style.getPropertyValue('--text2')),
        accent:ratio(style.getPropertyValue('--accent')),edge:style.boxShadow};
    }""")


def contrast(row):
    colors=row_colors(row)
    assert min(colors["primary"],colors["secondary"])>=4.5,colors
    assert colors["accent"]>=4.5,colors
    return colors


def profile(browser,params,label,admin,rich):
    user,a,uid=account(admin)
    peer,b,bid=account(admin)
    cid=call("/chats/group",a,json={"name":CHAT,"member_ids":[bid]})["id"]
    path=f"/chats/{cid}"
    def send(token,text,thread=None):
        fields={"thread_root_id":thread} if thread else {}
        if rich:
            return call(path+"/messages/rich",token,json={"content_format":"rich-v1","client_id":str(uuid4()),
                "rich_content":{"blocks":[{"type":"paragraph","runs":[{"text":text,"marks":[]}]}]},**fields})["id"]
        return call(path+"/messages",token,json={"content":text,**fields})["id"]
    root=send(b,"Peer group first")
    cont=send(b,"Peer continuation")
    own=send(a,"Own editable row")
    mention=send(b,"@"+user+" attention")
    thread_mention=send(b,"@"+user+" thread attention",root)
    page=browser.new_page(**params)
    page.set_default_timeout(12000)
    errors=[]
    page.on("pageerror",lambda e:errors.append(str(e)))
    touch=params.get("has_touch",False)
    try:
        page.goto(WEB)
        login(page,user)
        axe=Path(os.environ.get("QA_VISUAL_AXE",str(Path.home()/".cache/messenger-local-qa/npm/node_modules/axe-core/axe.min.js")))
        if axe.is_file():
            page.add_script_tag(path=str(axe))
        elif os.getenv("QA_CHAT_POLISH_MATRIX")=="1":
            raise AssertionError("Pinned axe asset required for chat polish matrix")
        open_chat(page)
        controls=header(page)
        timeline=page.locator('[data-composer="timeline"]')
        field=timeline.locator("textarea")
        expect(field).to_be_visible()
        preference(timeline,False)
        field.fill("Markdown draft **literal**")
        button,toolbar=preference(timeline,False)
        button.focus()
        button.press("Enter")
        preference(timeline,True)
        expect(field).to_have_value("Markdown draft **literal**")
        assert page.evaluate("(uid)=>localStorage.getItem('messenger:formatting-open:'+uid)",uid)=="true"
        audit(page,toolbar)
        mode_name="Визуальный редактор" if rich else "Визуальный режим"
        mode_button=toolbar.get_by_role("button",name=mode_name,exact=True)
        expect(mode_button).to_have_attribute("title",mode_name)
        assert mode_button.bounding_box()["width"]<=120
        expect(timeline.get_by_role("button",name="Отправить",exact=True)).to_be_visible()
        shot(page,label,"open-toolbar")
        if rich:
            mode_button.click()
            richfield=timeline.locator("[data-rich-composer] .ProseMirror")
            expect(richfield).to_be_visible()
            toolbar.get_by_role("button",name="Жирный текст",exact=True).click()
            page.keyboard.insert_text("Actual bold ")
            expect(richfield.locator("strong")).to_have_text("Actual bold ")
            button.click()
            preference(timeline,False)
            expect(richfield.locator("strong")).to_have_text("Actual bold ")
            button.click()
            toolbar.get_by_role("button",name="Markdown",exact=True).click()
            expect(field).to_have_value("Markdown draft **literal**")
        controls.get_by_role("button",name="Поиск по сообщениям",exact=True).click()
        query=page.get_by_placeholder("Поиск по сообщениям...")
        expect(query).to_be_focused()
        query.fill("Peer continuation")
        expect(page.locator("mark").filter(has_text="Peer continuation")).to_be_visible()
        query.press("Escape")
        expect(query).to_have_count(0)
        expect(field).to_have_value("Markdown draft **literal**")
        controls.get_by_role("button",name="Треды",exact=True).click()
        directory=page.get_by_role("region",name="Треды",exact=True)
        expect(directory.get_by_role("button").filter(has_text="Peer group first")).to_be_visible()
        directory.get_by_role("button",name="Закрыть треды",exact=True).click()
        # Menu is a single accessible contextual surface on every viewport.
        dots=controls.get_by_role("button",name="Действия чата",exact=True)
        dots.focus()
        dots.press("Enter")
        menu=page.get_by_role("dialog",name="Действия чата",exact=True)
        expect(menu).to_be_visible()
        # The existing compact modal starts on its close control (safe
        # dismissal); the anchored desktop popover starts at its first action.
        first="Закрыть меню" if params["viewport"]["width"]<768 else "Профиль группы"
        expect(menu.get_by_role("button",name=first,exact=True)).to_be_focused()
        expect(dots).to_have_attribute("aria-expanded","true")
        if first=="Закрыть меню":
            page.keyboard.press("Shift+Tab")
            expect(menu.get_by_role("button",name="Отметить непрочитанным",exact=True)).to_be_focused()
            page.keyboard.press("Tab")
            expect(menu.get_by_role("button",name=first,exact=True)).to_be_focused()
        else:
            page.keyboard.press("Tab")
            expect(menu.get_by_role("button",name="Добавить в избранное",exact=True)).to_be_focused()
        for moved in ("Профиль группы","Добавить в избранное","Отметить непрочитанным"):
            expect(menu.get_by_role("button",name=moved,exact=True)).to_be_visible()
        expect(menu.get_by_role("button",name="Закреплённые сообщения",exact=True)).to_have_count(0)
        audit(page,menu)
        shot(page,label,"menu")
        page.keyboard.press("Escape")
        expect(menu).to_have_count(0)
        expect(dots).to_be_focused()
        expect(dots).to_have_attribute("aria-expanded","false")
        expect(field).to_have_value("Markdown draft **literal**")
        chat_action(page,"Добавить в избранное").click()
        expect(chat_action(page,"Убрать из избранного")).to_have_attribute("aria-pressed","true")
        page.keyboard.press("Escape")
        controls.get_by_role("button",name="Закреплённые сообщения",exact=True).click()
        expect(page.get_by_role("region",name="Закреплённые сообщения",exact=True)).to_be_visible()
        # Close through the existing control, no hidden duplicate pin action.
        panel=page.get_by_role("region",name="Закреплённые сообщения",exact=True)
        panel.get_by_role("button",name="Закрыть",exact=True).click()
        chat_action(page,"Профиль группы").click()
        expect(page.get_by_text("Участники",exact=True)).to_be_visible()
        page.get_by_title("Закрыть (Esc)",exact=True).click()
        expect(field).to_have_value("Markdown draft **literal**")
        chat_action(page,"Отметить непрочитанным").click()
        expect(page.locator('[data-chat-actions="ready"]')).to_have_count(0)
        unread=next(chat for chat in call("/chats/",a,"GET")["chats"] if chat["id"]==cid)
        assert unread["manual_unread_token"] and unread["has_unread"],unread
        open_chat(page)
        expect(field).to_have_value("Markdown draft **literal**")
        # Main and thread share preference, but never their draft content.
        rootrow=page.locator(f'[data-msg-id="{root}"]')
        rootrow.hover()
        rootrow.get_by_title("Ответить в треде",exact=True).click()
        thread=page.locator('[data-composer="thread"]')
        expect(thread).to_be_visible()
        threadfield=thread.locator("textarea")
        expect(threadfield).to_have_value("")
        threadfield.fill("Thread independent draft")
        threadtoggle,_=preference(thread,True)
        threadtoggle.click()
        preference(thread,False)
        page.get_by_role("button",name="Закрыть треды",exact=True).click()
        preference(timeline,False)
        expect(field).to_have_value("Markdown draft **literal**")
        # Reload persists the preference and independent formats, not the
        # active inline editor. Rich mode switching retains exact dormant draft.
        page.reload()
        open_chat(page)
        preference(timeline,False)
        expect(field).to_have_value("Markdown draft **literal**")
        button,toolbar=preference(timeline,False)
        button.click()
        preference(timeline,True)
        if rich:
            toolbar.get_by_role("button",name="Визуальный редактор",exact=True).click()
            expect(timeline.locator(".ProseMirror strong")).to_have_text("Actual bold ")
            toolbar.get_by_role("button",name="Markdown",exact=True).click()
        rootrow.hover()
        rootrow.get_by_title("Ответить в треде",exact=True).click()
        expect(threadfield).to_have_value("Thread independent draft")
        preference(thread,True)
        page.get_by_role("button",name="Закрыть треды",exact=True).click()
        ownrow=page.locator(f'[data-msg-id="{own}"]')
        ownrow.hover()
        ownrow.get_by_role("button",name="Действия с сообщением",exact=True).click()
        page.get_by_role("button",name="Редактировать",exact=True).click()
        inline=ownrow.locator("[data-inline-editor]")
        expect(inline).to_be_visible()
        itoggle,inline_tools=preference(inline,True)
        expect(inline_tools.locator("[data-visual-toggle]")).to_have_count(0 if rich else 1)
        itoggle.click()
        preference(inline,False)
        inline.get_by_role("button",name="Отмена",exact=True).click()
        preference(timeline,False)
        expect(field).to_have_value("Markdown draft **literal**")
        # Verify all 16 actual palettes on narrowest profile, and both
        # themes on each engine. Preference reload occurs only once above.
        if axe.is_file() and page.evaluate("typeof axe==='undefined'"):
            page.add_script_tag(path=str(axe))
        settings=open_settings(page,CHAT)
        narrowest=params["viewport"]["width"]==320
        for mode,theme in (("dark","Тёмная"),("light","Светлая")):
            settings.get_by_role("button",name=theme,exact=True).click()
            group=settings.get_by_role("group",name="Цветовой акцент",exact=True)
            for key,accent in (ACCENTS if narrowest else (ACCENTS[0],ACCENTS[-1])):
                group.get_by_role("button",name=accent,exact=True).click()
                expect(page.locator("html")).to_have_attribute("data-accent",key)
                verify_colors(page)
                page.locator("[data-profile-menu]").click()
                open_chat(page)
                mentionrow=page.locator(f'[data-msg-id="{mention}"]')
                continuation=page.locator(f'[data-msg-id="{cont}"]')
                expect(mentionrow).to_have_attribute("data-mentioned","true")
                if not touch:
                    page.locator("aside").hover()
                peer_color=contrast(rootrow)
                own_color=contrast(ownrow)
                assert (sum(own_color["bg"])>sum(peer_color["bg"])) if mode=="light" else (sum(own_color["bg"])<sum(peer_color["bg"]))
                assert contrast(mentionrow)["edge"]!="none"
                if rich:
                    mention_contrast(mentionrow)
                if not touch:
                    before=contrast(rootrow)["bg"]
                    initial=contrast(continuation)["bg"]
                    continuation.hover()
                    assert contrast(continuation)["bg"]!=initial and contrast(rootrow)["bg"]==before
                    mentionrow.hover()
                    contrast(mentionrow)
                    page.locator("aside").hover()
                page.keyboard.press("Tab")
                mentionrow.focus()
                expect(mentionrow).to_be_focused()
                contrast(mentionrow)
                audit(page,mentionrow)
                header(page)
                if key==ACCENTS[0][0]:
                    shot(page,label,mode)
                # Same shared palette in thread, including mention metadata.
                rootrow.hover()
                rootrow.get_by_title("Ответить в треде",exact=True).click()
                trow=page.locator(f'[data-thread-message-id="{thread_mention}"]')
                expect(trow).to_have_attribute("data-mentioned","true")
                contrast(trow)
                if not touch:
                    trow.hover()
                    contrast(trow)
                page.keyboard.press("Tab")
                trow.focus()
                expect(trow).to_be_focused()
                contrast(trow)
                if rich:
                    mention_contrast(trow)
                audit(page,trow)
                page.get_by_role("button",name="Закрыть треды",exact=True).click()
                settings=open_settings(page,CHAT)
        settings.get_by_label("Язык",exact=True).select_option("en")
        page.locator("[data-profile-menu]").click()
        open_chat(page)
        header(page,"en")
        preference(timeline,False,"en")
        audit(page,page.locator('[data-chat-actions="ready"]'))
        shot(page,label,"en")
        # Open preference belongs to this user only. Share the same browser
        # storage with another verified account, without copying private drafts.
        en_toggle,_=preference(timeline,False,"en")
        en_toggle.click()
        _,en_toolbar=preference(timeline,True,"en")
        audit(page,en_toolbar)
        if touch:
            page.locator(".chat-area").get_by_role("button",name="Back to chats",exact=True).click()
        page.locator("[data-profile-menu]").click()
        page.locator('[data-profile-section="settings"]').click()
        page.get_by_label("Language",exact=True).select_option("ru")
        page.get_by_role("button",name="Настройки — Назад к профилю",exact=True).click()
        page.get_by_role("button",name="Выйти из аккаунта",exact=True).click()
        expect(page.get_by_placeholder("admin")).to_be_visible()
        login(page,peer)
        open_chat(page)
        preference(timeline,False)
        expect(field).to_have_value("")
        assert page.evaluate("(uid)=>localStorage.getItem('messenger:formatting-open:'+uid)",uid)=="true"
        assert not errors,errors
        print(f"PASS {label}: compact header, actual menu/profile/pins/favorite/unread and focus, typed independent drafts, shared persisted toolbar, {'16' if narrowest else '4'} accent palettes, thread/inline parity, RU/EN axe0",flush=True)
    except Exception:
        shot(page,label,"failure")
        raise
    finally:
        page.close()
        call(path,a,"DELETE")


def main():
    require_local_qa(os.environ)
    admin=call("/auth/login",json={"username":"admin","password":os.environ["ADMIN_PASSWORD"]})["access_token"]
    rich=call("/capabilities",admin,"GET")["rich_v1_write_enabled"]
    try:
        with sync_playwright() as pw:
            profiles=[("chromium",1366,768,None)]
            if os.getenv("QA_CHAT_POLISH_MATRIX")=="1":
                profiles.extend([("chromium",360,780,"Pixel 7"),("chromium",320,640,"Pixel 7"),
                  ("firefox",1366,768,None),("webkit",1366,768,None),("webkit",390,844,"iPhone 13")])
            for engine,width,height,device in profiles:
                browser=getattr(pw,engine).launch(**({"executable_path":os.environ["CHROMIUM_PATH"]} if engine=="chromium" and os.getenv("CHROMIUM_PATH") else {}))
                try:
                    profile(browser,{**(pw.devices[device] if device else {}),"viewport":{"width":width,"height":height},"locale":"ru-RU"},
                            f"{engine}-{width}-{'rich' if rich else 'markdown'}",admin,rich)
                finally:
                    browser.close()
    finally:
        cleanup_users()


if __name__=="__main__":
    main()
