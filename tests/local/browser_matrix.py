"""Cross-engine real-app smoke and axe findings, disposable stack only."""
import json
import os
import re
from pathlib import Path
import shutil

from playwright.sync_api import expect, sync_playwright

from tests.local.guard import require_local_qa

require_local_qa(os.environ)
from tests.browser.support import WEB, account, call, cleanup_users, user_password  # noqa: E402


# Localized user-visible menu labels and their corresponding sections.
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


def check_mobile_chat_back(page, locale, expected_draft=None):
    """The actual touch-layout Back action is named, tappable and keyboard usable."""
    label = "Назад к чатам" if locale == "ru" else "Back to chats"
    row = page.locator("aside").get_by_text("Cross browser QA", exact=True)
    editor = page.locator(".chat-area textarea")
    back = page.locator(".chat-area").get_by_role("button", name=label, exact=True)
    expect(back).to_be_visible()
    if expected_draft is not None:
        expect(editor).to_have_value(expected_draft)
    draft = f"Unsent {locale} draft"
    editor.fill(draft)
    back.tap()
    expect(row).to_be_visible()
    row.tap()
    expect(editor).to_have_value(draft)
    back.focus()
    expect(back).to_be_focused()
    back.press("Enter")
    expect(row).to_be_visible()
    row.tap()
    expect(editor).to_have_value(draft)
    back.tap()
    expect(row).to_be_visible()
    return draft


def check_profile_navigation(page):
    page.get_by_title("Профиль", exact=True).click()
    findings = []
    for locale, screens in PROFILE_SCREENS.items():
        back = "Назад к профилю" if locale == "ru" else "Back to profile"
        for index, (title, subtitle) in enumerate(screens):
            edit=title in ("Редактировать профиль","Edit profile")
            menu = page.locator('[data-profile-section="editProfile"]') if edit else page.get_by_role("button", name=f"{title} {subtitle}", exact=True)
            if edit:
                expect(menu).to_have_accessible_name(re.compile(re.escape(title)))
            expect(menu).to_be_visible()
            menu.click()
            # Locate the actual visible header independently of its accessible
            # name so the axe rule can detect the original regression.
            header = page.locator("aside button[class*='_subHeader_']").filter(has_text=title)
            expect(header).to_be_visible()
            header.scroll_into_view_if_needed()
            # The profile sub-screen has a 200ms slide-in; axe excludes
            # elements with transient opacity/position. Audit its settled UI.
            header.evaluate("""async el => {
                const animations = [];
                for (let node=el; node; node=node.parentElement)
                    animations.push(...node.getAnimations());
                await Promise.allSettled(animations.map(a=>a.finished));
            }""")
            if index == 0:
                expect(page.get_by_role("region", name=title, exact=True)).to_be_visible()
            audit = header.evaluate("""async el => {
                const r = await axe.run(el, {runOnly: ['label-content-name-mismatch']});
                return {violations:r.violations.map(v=>({id:v.id,nodes:v.nodes.map(n=>n.target)})),
                        passed:r.passes.some(v=>v.id==='label-content-name-mismatch'),
                        incomplete:r.incomplete.map(v=>({id:v.id,nodes:v.nodes.map(n=>n.failureSummary)})),
                        inapplicable:r.inapplicable.map(v=>v.id)};
            }""")
            assert not audit["violations"], (locale, title, audit)
            assert audit["passed"], (locale, title, "header rule was not exercised", audit)
            expect(header).to_have_accessible_name(f"{title} — {back}")
            findings.append({"locale": locale, "title": title, "violations": audit["violations"]})

            if title in ("Безопасность","Security"):
                parent_label="Назад к безопасности" if locale=="ru" else "Back to security"
                password_title="Изменить пароль" if locale=="ru" else "Change password"
                password_row=page.locator('[data-profile-section="password"]')
                password_row.click()
                password_header=page.locator("aside button[class*='_subHeader_']").filter(has_text=password_title)
                expect(password_header).to_have_accessible_name(f"{password_title} — {parent_label}")
                expect(page.get_by_role("form",name=password_title,exact=True)).to_be_visible()
                password_audit=password_header.evaluate("""async el=>{
                  const r=await axe.run(el,{runOnly:['label-content-name-mismatch']});
                  return {violations:r.violations.map(v=>v.id),passed:r.passes.some(v=>v.id==='label-content-name-mismatch')};
                }""")
                assert not password_audit["violations"] and password_audit["passed"],password_audit
                findings.append({"locale":locale,"title":password_title,"violations":password_audit["violations"]})
                password_header.press("Enter")
                expect(password_row).to_be_focused()
                session_title="Активные сеансы" if locale=="ru" else "Active sessions"
                row=page.locator('[data-profile-section="sessions"]')
                row.click()
                session_header=page.locator("aside button[class*='_subHeader_']").filter(has_text=session_title)
                expect(session_header).to_have_accessible_name(f"{session_title} — {parent_label}")
                expect(page.get_by_role("region",name=session_title,exact=True)).to_be_visible()
                session_audit=session_header.evaluate("""async el=>{
                  const r=await axe.run(el,{runOnly:['label-content-name-mismatch']});
                  return {violations:r.violations.map(v=>v.id),passed:r.passes.some(v=>v.id==='label-content-name-mismatch')};
                }""")
                assert not session_audit["violations"] and session_audit["passed"],session_audit
                findings.append({"locale":locale,"title":session_title,"violations":session_audit["violations"]})
                session_header.press("Enter")
                expect(row).to_be_focused()
                expect(header).to_be_visible()

            # Changing language in the actual Settings screen must update the
            # accessible name without a reload, while keeping the localized visible title.
            if locale == "ru" and index == len(screens) - 1:
                page.get_by_label("Язык", exact=True).select_option("en")
                header = page.get_by_role("button", name="Settings — Back to profile", exact=True)
                expect(header).to_be_visible()
            header.focus()
            expect(header).to_be_focused()
            header.press("Enter")
            next_title, next_subtitle = (PROFILE_SCREENS["en"][index] if locale == "ru" and index == len(screens) - 1
                                         else (title, subtitle))
            if edit:
                expect(page.locator('[data-profile-section="editProfile"]')).to_be_visible()
            else:
                expect(page.get_by_role("button", name=f"{next_title} {next_subtitle}", exact=True)).to_be_visible()
    return findings


def main():
    admin=call('/auth/login',json={'username':'admin','password':os.environ['ADMIN_PASSWORD']})['access_token']
    alice,a,_=account(admin)
    bob,b,bid=account(admin)
    cid=call('/chats/group',a,json={'name':'Cross browser QA','member_ids':[bid]})['id']
    path=f'/chats/{cid}'
    root=call(path+'/messages',b,json={'content':'Cross-engine initial message'})['id']
    report=[]
    results=Path(os.environ["MESSENGER_QA_RESULTS"])
    axe=Path.home()/'.cache/messenger-local-qa/npm/node_modules/axe-core/axe.min.js'
    if not axe.is_file():
        raise RuntimeError("Install pinned local axe-core to run browser-matrix")
    try:
        with sync_playwright() as pw:
            for name,mobile in (("chromium",False),("chromium",True),("firefox",False),("webkit",False),("webkit",True)):
                engine=getattr(pw,name)
                options={}
                if name=="chromium" and shutil.which("google-chrome"):
                    options["executable_path"]=shutil.which("google-chrome")
                browser=engine.launch(**options)
                try:
                    context=browser.new_context(**(pw.devices['Pixel 7' if name == 'chromium' else 'iPhone 13'] if mobile else
                                                     {'viewport':{'width':1280,'height':800}}))
                    page=context.new_page()
                    page.set_default_timeout(12000)
                    errors=[]
                    page.on('pageerror',lambda error: errors.append(str(error)))
                    page.add_init_script(path=str(axe))
                    page.goto(WEB)
                    page.get_by_placeholder("admin").fill(alice)
                    page.locator('input[type="password"]').fill(user_password)
                    page.get_by_text("Войти",exact=True).click()
                    page.get_by_title('Профиль',exact=True).wait_for()
                    page.locator('aside').get_by_text('Cross browser QA',exact=True).click()
                    expect(page.locator(f'[data-msg-id="{root}"]')).to_be_visible()
                    text=f'{name} {"mobile" if mobile else "desktop"} send'
                    editor=page.locator('.chat-area textarea')
                    editor.fill(text)
                    if mobile:
                        page.get_by_role('button',name='Отправить',exact=True).click()
                    else:
                        editor.press('Enter')
                    expect(page.get_by_text(text,exact=True)).to_be_visible()
                    assert any(m["content"]==text for m in call(path+'/messages?mark_read=false',a,'GET')['messages'])
                    findings=page.evaluate("""async () => {
                        const result=await axe.run();
                        return result.violations.map(v=>({id:v.id,impact:v.impact,description:v.description,
                            nodes:v.nodes.map(n=>({target:n.target,failureSummary:n.failureSummary}))}));
                    }""")
                    chat_back = []
                    if mobile:
                        draft = check_mobile_chat_back(page, "ru")
                        chat_back.append({"locale": "ru", "tap": True, "keyboard": True, "draft": True})
                    profile_navigation = check_profile_navigation(page)
                    if mobile:
                        # The profile matrix switched the actual app to English.
                        page.get_by_title("Profile", exact=True).click()
                        page.locator("aside").get_by_text("Cross browser QA", exact=True).tap()
                        check_mobile_chat_back(page, "en", expected_draft=draft)
                        chat_back.append({"locale": "en", "tap": True, "keyboard": True, "draft": True})
                    report.append({"engine":name,"mobile":mobile,"violations":findings,
                                   "profile_navigation":profile_navigation,"mobile_chat_back":chat_back})
                    (results/"axe.json").write_text(json.dumps(report,indent=2,ensure_ascii=False))
                    assert not errors,errors
                    print(f"PASS: {name} {'mobile' if mobile else 'desktop'}; axe {len(findings)} rule findings")
                finally:
                    browser.close()
    finally:
        call(path,a,'DELETE')
        cleanup_users()


if __name__=="__main__":
    main()
