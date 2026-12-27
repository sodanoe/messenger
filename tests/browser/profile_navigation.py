"""Actual fixed profile header, level navigation, scroll and focus contract."""
import os
import re
from pathlib import Path

from playwright.sync_api import expect, sync_playwright

from tests.browser.appearance_accents import ACCENTS, verify_colors
from tests.browser.support import WEB, account, call, cleanup_users, user_password
from tests.local.guard import require_local_qa

KEYS = ("about", "editProfile", "privacy", "settings")
PROFILE_SCREENS = {
    "ru": (
        ("О приложении", "Версия и история изменений"),
        ("Редактировать профиль", "Имя, статус"),
        ("Безопасность", "Пароль, сеансы и блокировки"),
        ("Настройки", "Тема, уведомления, язык"),
    ),
    "en": (
        ("About", "Version and release history"),
        ("Edit profile", "Name, status"),
        ("Security", "Password, sessions and blocked users"),
        ("Settings", "Theme, notifications, language"),
    ),
}


def screenshot(page, label, name):
    if directory := os.getenv("MESSENGER_QA_RESULTS"):
        page.screenshot(path=str(Path(directory)/f"profile-{label}-{name}.png"))


def geometry(back):
    return back.evaluate("""el => {
      const r=el.getBoundingClientRect(),icon=el.querySelector('svg').getBoundingClientRect();
      return [r.x,r.y,r.width,r.height,icon.x,icon.y,icon.width,icon.height];
    }""")


def same_geometry(expected, actual):
    assert all(abs(a-b)<0.6 for a,b in zip(expected,actual)), (expected,actual)


def audit(page, root):
    if not page.evaluate("typeof axe !== 'undefined'"):
        return
    findings=root.evaluate("""async el => (await axe.run(el)).violations.map(v=>({
      id:v.id,nodes:v.nodes.map(n=>n.target)
    }))""")
    assert not findings,(root.get_attribute("data-profile-screen"),findings)


def check_sections(page, locale, label, measure_all_accents=False, touch=False):
    sidebar=page.locator('aside[data-profile-screen]')
    content=sidebar.locator('[data-profile-content]')
    back_label="Назад к профилю" if locale=="ru" else "Back to profile"
    avatar=sidebar.locator('[data-profile-menu]')
    expect(avatar).to_be_focused()
    expect(sidebar.locator('[class*="_profileCard_"]')).to_have_count(1)
    screenshot(page,label,f"{locale}-root")
    fixed=None
    for key,(title,subtitle) in zip(KEYS,PROFILE_SCREENS[locale]):
        if key=="editProfile":
            menu=sidebar.locator('[data-profile-section="editProfile"]')
            expect(menu).to_have_accessible_name(re.compile(re.escape(title)))
        else:
            menu=sidebar.get_by_role("button",name=f"{title} {subtitle}",exact=True)
        menu.scroll_into_view_if_needed()
        menu.focus()
        root_scroll=content.evaluate("el=>el.scrollTop")
        menu.press("Enter")
        expect(sidebar).to_have_attribute("data-profile-screen",key)
        back=sidebar.get_by_role("button",name=f"{title} — {back_label}",exact=True)
        expect(back).to_be_focused()  # independent of lazy module load
        expect(sidebar.locator('[data-profile-header]')).to_have_count(1)
        expect(sidebar.locator('[data-profile-back]')).to_have_count(1)
        expect(sidebar.locator('[class*="_profileCard_"]')).to_have_count(0)
        expect(sidebar.locator('[data-profile-menu]')).to_be_visible()
        assert content.evaluate("el=>el.scrollTop") == 0
        if key=="about":
            expect(sidebar.get_by_role("region",name=title,exact=True)).to_be_visible()
            expect(back).to_be_focused()
        if key=="privacy":
            # The fixed header precedes three independent lazy security sections.
            # Measure overflowing content only after the actual panels and status arrive.
            expect(sidebar.locator('[data-security-part]')).to_have_count(5)
            recovery_label="Коды восстановления пароля" if locale=="ru" else "Password recovery codes"
            expect(sidebar.get_by_role("region",name=recovery_label,exact=True)).to_be_visible()
            status_label="2FA выключена" if locale=="ru" else "2FA disabled"
            expect(sidebar.get_by_text(status_label,exact=True)).to_be_visible()
            expect(sidebar.locator('[data-security-part="blocked"] [role="status"]')).to_have_count(0)
            expect(back).to_be_focused()
        actual=geometry(back)
        if fixed is None:
            fixed=actual
        else:
            same_geometry(fixed,actual)
        assert page.evaluate("document.documentElement.scrollWidth <= document.documentElement.clientWidth")
        assert actual[1]>=0 and actual[3]>=44
        audit(page,sidebar)
        screenshot(page,label,f"{locale}-{key}")
        if key=="about":
            # Keep the default compact summary proof, then explicitly open a
            # long technical section to test scrolling and the pinned header.
            latest=sidebar.locator('[data-release-entry]').first
            expect(latest).to_have_attribute("open","")
            technical=latest.locator('[data-technical-notes]')
            expect(technical).not_to_have_attribute("open","")
            technical.locator("summary").click()
            expect(technical.locator("li").first).to_be_visible()
        content.evaluate("el=>el.scrollTop=el.scrollHeight")
        same_geometry(actual,geometry(back))
        if key in ("about","privacy","settings"):
            assert content.evaluate("el=>el.scrollTop>0")
            screenshot(page,label,f"{locale}-{key}-scrolled")
        if key=="privacy":
            expect(sidebar.locator('[data-security-part]')).to_have_count(5)
            assert sidebar.locator('[data-security-part]').evaluate_all("els=>els.map(e=>e.dataset.securityPart)")==["privacy","password","totp","sessions","blocked"]
            password_title="Изменить пароль" if locale=="ru" else "Change password"
            parent_label="Назад к безопасности" if locale=="ru" else "Back to security"
            password=sidebar.locator('[data-profile-section="password"]')
            password.scroll_into_view_if_needed()
            password.focus()
            prior_scroll=content.evaluate("el=>el.scrollTop")
            for via_escape in (True,False):
                password.press("Enter")
                expect(sidebar).to_have_attribute("data-profile-screen","password")
                password_back=sidebar.get_by_role("button",name=f"{password_title} — {parent_label}",exact=True)
                expect(password_back).to_be_focused()
                form=sidebar.get_by_role("form",name=password_title,exact=True)
                expect(form.locator('input[autocomplete="current-password"]')).to_have_value("")
                expect(form.locator('input[autocomplete="new-password"]')).to_have_count(2)
                for field in form.locator('input[type=password]').all():
                    expect(field).to_have_value("")
                same_geometry(actual,geometry(password_back))
                audit(page,sidebar)
                screenshot(page,label,f"{locale}-password")
                if via_escape:
                    page.keyboard.press("Escape")
                else:
                    password_back.press("Enter")
                expect(sidebar).to_have_attribute("data-profile-screen","privacy")
                expect(password).to_be_focused()
                expect(content).not_to_have_attribute("data-profile-restoring","")
                assert abs(content.evaluate("el=>el.scrollTop")-prior_scroll)<2
            # Sessions is now a true child of Security: same fixed geometry,
            # Back and Escape return to the exact row, not the root profile.
            session_title="Активные сеансы" if locale=="ru" else "Active sessions"
            parent_label="Назад к безопасности" if locale=="ru" else "Back to security"
            sessions=sidebar.locator('[data-profile-section="sessions"]')
            sessions.scroll_into_view_if_needed()
            sessions.focus()
            security_scroll=content.evaluate("el=>el.scrollTop")
            for via_escape in (True,False):
                sessions.press("Enter")
                expect(sidebar).to_have_attribute("data-profile-screen","sessions")
                session_back=sidebar.get_by_role("button",name=f"{session_title} — {parent_label}",exact=True)
                expect(session_back).to_be_focused()
                expect(sidebar.get_by_role("region",name=session_title,exact=True)).to_be_visible()
                same_geometry(actual,geometry(session_back))
                audit(page,sidebar)
                screenshot(page,label,f"{locale}-sessions")
                if via_escape:
                    page.keyboard.press("Escape")
                else:
                    session_back.press("Enter")
                expect(sidebar).to_have_attribute("data-profile-screen","privacy")
                expect(sessions).to_be_focused()
                expect(content).not_to_have_attribute("data-profile-restoring","")
                assert abs(content.evaluate("el=>el.scrollTop")-security_scroll)<2
                same_geometry(actual,geometry(back))
        if key=="settings":
            # Use actual theme, accent and language controls; don't rebuild the
            # profile just to apply an appearance preference.
            if locale=="ru":
                page.get_by_role("button",name="Тёмная",exact=True).click()
                expect(page.locator("html")).to_have_attribute("data-theme","dark")
                if measure_all_accents:
                    group=sidebar.get_by_role("group",name="Цветовой акцент")
                    for theme,name in (("dark","Тёмная"),("light","Светлая")):
                        if page.locator("html").get_attribute("data-theme")!=theme:
                            sidebar.get_by_role("button",name=name,exact=True).click()
                        for accent,accent_label in ACCENTS:
                            group.get_by_role("button",name=accent_label,exact=True).click()
                            expect(page.locator("html")).to_have_attribute("data-accent",accent)
                            verify_colors(page)
                            same_geometry(actual,geometry(back))
                            audit(page,sidebar)
                    sidebar.get_by_role("button",name="Тёмная",exact=True).click()
                sidebar.get_by_label("Язык",exact=True).select_option("en")
                back=sidebar.get_by_role("button",name="Settings — Back to profile",exact=True)
                expect(back).to_be_visible()
                same_geometry(actual,geometry(back))
                audit(page,sidebar)
                screenshot(page,label,"en-settings-dark")
            else:
                expect(page.locator("html")).to_have_attribute("data-theme","dark")
        # Pointer Back, keyboard activation, and Escape from scrolled content
        # all return one level to the exact original row.
        if key in ("privacy","settings"):
            page.keyboard.press("Escape")
        elif key=="about":
            (back.tap if touch else back.click)()
        else:
            back.press("Enter")
        expect(sidebar).to_have_attribute("data-profile-screen","profile")
        opener=sidebar.locator(f'[data-profile-section="{key}"]')
        expect(opener).to_be_focused()
        assert abs(content.evaluate("el=>el.scrollTop")-root_scroll)<2, (label,locale,key,root_scroll)
    print(f"{label} {locale}: fixed Back geometry {fixed}",flush=True)
    page.keyboard.press("Escape")
    expect(sidebar).to_have_count(0)
    expect(page.locator('[data-profile-menu]')).to_be_focused()


def run_profile(browser, user, cid, label, viewport, device=None, accents=False):
    errors=[]
    page=browser.new_page(**(device or {"viewport":viewport}))
    touch=bool(device and device.get("has_touch"))

    def activate(locator):
        (locator.tap if touch else locator.click)()
    page.set_default_timeout(12000)
    page.on("pageerror",lambda e:errors.append(str(e)))
    try:
        page.goto(WEB)
        page.get_by_placeholder("admin").fill(user)
        page.locator("input[type=password]").fill(user_password)
        page.get_by_role("button",name="Войти",exact=True).click()
        profile=page.locator('[data-profile-menu]')
        expect(profile).to_be_visible()
        axe=Path(os.environ.get("QA_VISUAL_AXE",str(Path.home()/".cache/messenger-local-qa/npm/node_modules/axe-core/axe.min.js")))
        if axe.is_file():
            page.add_script_tag(path=str(axe))
            print(f"{label}: axe-core enabled",flush=True)
        elif os.getenv("QA_PROFILE_MATRIX")=="1":
            raise RuntimeError("Pinned axe-core required for the dedicated profile matrix")
        else:
            print("Optional axe audit unavailable; geometry and keyboard assertions still run",flush=True)
        row=page.locator("aside").get_by_text("Profile navigation QA",exact=True)
        activate(row)
        editor=page.locator(".chat-area textarea")
        editor.fill("Safe unsent navigation draft")
        if page.evaluate("matchMedia('(max-width:767px)').matches"):
            activate(page.locator(".chat-area").get_by_role("button",name="Назад к чатам",exact=True))
            expect(row).to_be_visible()
        activate(profile)
        check_sections(page,"ru",label,accents,touch)
        activate(profile)
        check_sections(page,"en",label,touch=touch)
        # Existing direct avatar shortcut from a child still closes the whole
        # profile, returning to the same chat and retained composer draft.
        activate(profile)
        activate(page.locator('[data-profile-section="about"]'))
        activate(profile)
        expect(profile).to_be_focused()
        activate(row)
        expect(editor).to_have_value("Safe unsent navigation draft")
        assert not errors,errors
    except Exception:
        screenshot(page,label,"failure")
        raise
    finally:
        page.close()


def main():
    require_local_qa(os.environ)
    admin=call("/auth/login",json={"username":"admin","password":os.environ["ADMIN_PASSWORD"]})["access_token"]
    try:
        with sync_playwright() as pw:
            wide={"width":1366,"height":768}
            profiles=[("chromium",wide,None)]
            for width,height in ((360,780),(320,640)):
                viewport={"width":width,"height":height}
                device={**pw.devices["Pixel 7"],"viewport":viewport}
                profiles.append(("chromium",viewport,device))
            if os.getenv("QA_PROFILE_MATRIX")=="1":
                profiles.extend([("firefox",{"width":1366,"height":768},None),("webkit",{"width":1366,"height":768},None),("webkit",None,pw.devices["iPhone 13"])])
            for engine,viewport,device in profiles:
                user,token,_=account(admin)
                cid=call("/chats/group",token,json={"name":"Profile navigation QA","member_ids":[]})["id"]
                label=f"{engine}-{viewport['width'] if viewport else 'iphone13'}"
                browser=getattr(pw,engine).launch(**({"executable_path":os.environ["CHROMIUM_PATH"]} if engine=="chromium" and os.getenv("CHROMIUM_PATH") else {}))
                try:
                    run_profile(browser,user,cid,label,viewport,device,engine=="chromium" and viewport["width"]==320)
                    print(f"PASS {label}: fixed geometry RU/EN, Back/Escape, focus, scroll, draft",flush=True)
                finally:
                    browser.close()
                    call(f"/chats/{cid}",token,"DELETE")
    finally:
        cleanup_users()


if __name__=="__main__":
    main()
