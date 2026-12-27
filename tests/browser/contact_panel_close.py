"""Profile close stays inside its scrollable panel, including ultrawide desktops."""
import os
from pathlib import Path

from playwright.sync_api import expect, sync_playwright

from tests.browser.support import WEB, account, call, chat_action, cleanup_users, photo, settings, user_password

GROUP = "Contact panel geometry QA"


def screenshot(page, tag):
    if target := os.getenv("MESSENGER_QA_RESULTS"):
        page.screenshot(path=str(Path(target) / f"contact-close-{tag}.png"), scale="css")


def geometry(panel, close):
    return panel.evaluate("""(el, button) => {
        const p=el.getBoundingClientRect(), b=button.getBoundingClientRect();
        const point=document.elementFromPoint(b.x+b.width/2,b.y+b.height/2);
        return {panelLeft:p.left,panelRight:p.right,panelTop:p.top,buttonLeft:b.left,
          buttonRight:b.right,buttonTop:b.top,top:b.top-p.top,right:p.right-b.right,
          scroll:el.scrollTop,max:el.scrollHeight-el.clientHeight,
          scrollportRight:p.left+el.clientLeft+el.clientWidth-b.right,
          inside:b.left>=p.left&&b.right<=p.right&&b.top>=p.top&&b.bottom<=p.bottom,
          hit:point===button||button.contains(point)};
    }""", close.element_handle())


def check_geometry(page, panel, close, tag, errors):
    page.wait_for_function("""() => [...document.querySelector('[data-media-panel]').getAnimations()]
      .every(a=>a.playState!=='running')""")
    g = geometry(panel, close)
    print(tag, g, flush=True)
    screenshot(page, tag)
    # Borders and engine-specific scrollbar gutters may add up to a few px.
    if not (g["inside"] and g["hit"] and 13 <= g["scrollportRight"] <= 15 and 13 <= g["top"] <= 16):
        errors.append((tag, g))
    return g


def login(browser, username, errors, viewport, touch=False):
    page = browser.new_page(viewport=viewport, has_touch=touch,
                            is_mobile=touch)
    page.set_default_timeout(12000)
    page.on("pageerror", lambda e: errors.append(str(e)))
    page.goto(WEB)
    page.get_by_placeholder("admin").fill(username)
    page.locator("input[type=password]").fill(user_password)
    page.get_by_role("button", name="Войти", exact=True).click()
    expect(page.get_by_title("Профиль", exact=True)).to_be_visible()
    return page


def open_panel(page, name, direct=False, keyboard=False, touch=False):
    row=page.locator("aside").get_by_text(name, exact=True)
    (row.tap if touch else row.click)()
    # Chat selection schedules its existing tail-reset/overlay close on RAF.
    # Open only after the actual selected conversation and history have settled,
    # not during a prior chat's pending navigation effect.
    expect(page.get_by_title("К последнему сообщению")).to_have_text(name)
    page.wait_for_function("Number(document.querySelector('[data-message-scroll]')?.dataset.loaded)>0")
    page.evaluate("new Promise(resolve=>requestAnimationFrame(()=>requestAnimationFrame(resolve)))")
    action_name = "Профиль пользователя" if direct else "Профиль группы"
    dots = page.get_by_role("button",name="Действия чата",exact=True)
    if keyboard:
        dots.focus()
        dots.press("Enter")
        menu = page.get_by_role("dialog",name="Действия чата",exact=True)
        action = menu.get_by_role("button",name=action_name,exact=True)
        if page.evaluate("matchMedia('(max-width:767px)').matches"):
            page.keyboard.press("Tab")
        expect(action).to_be_focused()
        page.keyboard.press("Enter")
    elif touch:
        dots.tap()
        page.get_by_role("dialog",name="Действия чата",exact=True).get_by_role("button",name=action_name,exact=True).tap()
    else:
        chat_action(page, action_name).click()
    panel = page.locator("[data-media-panel]")
    close = panel.get_by_title("Закрыть (Esc)", exact=True)
    expect(panel).to_be_visible()
    expect(close).to_be_visible()
    expect(close).to_have_accessible_name("Закрыть (Esc)")
    if keyboard:
        expect(close).to_be_focused()
        page.keyboard.press("Tab")
        expect(panel.get_by_role("button",name="Отключить уведомления чата",exact=True)).to_be_focused()
        page.keyboard.press("Shift+Tab")
        expect(close).to_be_focused()
    else:
        expect(dots).to_be_focused()
    return panel, close


def exercise_desktop(browser, user, peer, label, failures, errors):
    page = login(browser, user, errors, {"width": 1920, "height": 1080})
    try:
        # Both profile contexts exercise both the original and capped app width.
        settings(page)
        page.get_by_role("button", name="Светлая", exact=True).click()
        expect(page.locator("html")).to_have_attribute("data-theme", "light")
        page.get_by_title("Профиль",exact=True).click()
        for width, height in ((1920,1080),(2560,1440),(3840,2160)):
            page.set_viewport_size({"width":width,"height":height})
            panel, close = open_panel(page, peer, direct=True, keyboard=True)
            tag=f"{label}-{width}-light-direct"
            check_geometry(page,panel,close,tag,failures)
            page.keyboard.press("Escape" if width==1920 else "Enter")
            expect(panel).to_have_count(0)
            expect(page.get_by_role("button",name="Действия чата",exact=True)).to_be_focused()
            panel, close = open_panel(page, GROUP)
            expect(panel.get_by_label("Открыть фото")).to_have_count(96)
            tag=f"{label}-{width}-light-group"
            g=check_geometry(page,panel,close,tag,failures)
            # Actual wheel over the gallery; verify scroll owner and close still anchored.
            assert g["max"]>150,g
            page.mouse.move(g["panelLeft"]+140,g["panelTop"]+height-70)
            page.mouse.wheel(0,600)
            page.wait_for_function("document.querySelector('[data-media-panel]').scrollTop > 100")
            check_geometry(page,panel,close,tag+"-scrolled",failures)
            # Native pointer hit test and click, not forced or JS.
            rect=close.bounding_box()
            page.mouse.move(rect["x"]+rect["width"]/2,rect["y"]+rect["height"]/2)
            page.mouse.click(rect["x"]+rect["width"]/2,rect["y"]+rect["height"]/2)
            expect(panel).to_have_count(0)
            expect(page.get_by_role("button",name="Действия чата",exact=True)).to_be_focused()
        settings(page)
        page.get_by_role("button",name="Тёмная",exact=True).click()
        expect(page.locator("html")).to_have_attribute("data-theme","dark")
        page.get_by_title("Профиль",exact=True).click()
        page.set_viewport_size({"width":2560,"height":1440})
        panel,close=open_panel(page,GROUP,keyboard=True)
        check_geometry(page,panel,close,f"{label}-2560-dark",failures)
        # Resize an already open panel across fixed mobile and desktop flex layout.
        for width,height in ((360,800),(320,700),(2560,1440)):
            page.set_viewport_size({"width":width,"height":height})
            check_geometry(page,panel,close,f"{label}-resize-{width}",failures)
        # Escape while typing outside the desktop panel must not move focus.
        composer=page.locator('[data-composer="timeline"] textarea')
        composer.focus()
        expect(composer).to_be_focused()
        page.keyboard.press("Escape")
        expect(panel).to_have_count(0)
        expect(composer).to_be_focused()
    finally:
        page.close()


def exercise_touch(browser,user,peer,label,failures,errors):
    page=login(browser,user,errors,{"width":320,"height":700},touch=True)
    try:
        for index,(width,height,name) in enumerate(((320,700,peer),(360,800,GROUP))):
            page.set_viewport_size({"width":width,"height":height})
            if index:
                page.get_by_role("button",name="Назад к чатам",exact=True).tap()
            panel,close=open_panel(page,name,direct=not index,touch=True)
            check_geometry(page,panel,close,f"{label}-touch-{width}",failures)
            close.tap()
            expect(panel).to_have_count(0)
            expect(page.get_by_role("button",name="Действия чата",exact=True)).to_be_focused()
    finally:
        page.close()


def main():
    admin=call("/auth/login",json={"username":"admin","password":os.environ["ADMIN_PASSWORD"]})["access_token"]
    user,a,_=account(admin)
    peer,b,bid=account(admin)
    call("/contacts",a,json={"username":peer})
    direct=call("/chats/direct",a,json={"user_id":bid})["id"]
    call(f"/chats/{direct}/messages",a,json={"content":"Contact profile"})
    group=call("/chats/group",a,json={"name":GROUP,"member_ids":[bid]})["id"]
    path=f"/chats/{group}"
    # More than 2160px of gallery content in a 320px panel.
    for index in range(96):
        media=call("/media/upload",a,files={"file":(f"photo-{index}.png",photo.getvalue(),"image/png")})
        call(path+"/messages",a,json={"content":str(index),"media_id":media["id"]})
    failures=[]
    errors=[]
    try:
        with sync_playwright() as pw:
            engines=("chromium","firefox","webkit") if os.getenv("QA_CONTACT_CLOSE_MATRIX")=="1" else ("chromium",)
            if subset:=os.getenv("QA_CONTACT_CLOSE_ENGINES"):
                engines=tuple(subset.split(","))
                assert engines and set(engines)<= {"chromium","firefox","webkit"},engines
            for engine in engines:
                browser=getattr(pw,engine).launch(**({"executable_path":os.getenv("CHROMIUM_PATH")} if engine=="chromium" else {}))
                try:
                    exercise_desktop(browser,user,peer,engine,failures,errors)
                    if engine!="firefox":
                        exercise_touch(browser,user,peer,engine,failures,errors)
                finally:
                    browser.close()
        assert not errors,errors
        assert not failures,failures
        print("PASS: close anchored to profile panel, native click/scroll/keyboard/touch and viewport transitions")
    finally:
        call(path,a,"DELETE")
        cleanup_users()


if __name__=="__main__":
    main()
