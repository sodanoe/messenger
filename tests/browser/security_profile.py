"""Password screen, fresh factor and enrollment policy on disposable accounts."""
import asyncio
from concurrent.futures import ThreadPoolExecutor
import os
from pathlib import Path
import time
import uuid

import pyotp
from playwright.sync_api import expect, sync_playwright

from tests.browser import support
from tests.browser.appearance_accents import ACCENTS,verify_colors
from tests.browser.profile_navigation import audit,screenshot
from tests.browser.totp import leave_only_final_code
from tests.local.guard import require_local_qa

PATH="/auth/change-password"
FIELDS=("Введите старый пароль","Введите новый пароль","Повторите новый пароль")


def create_account(admin):
    user,token,uid=support.account(admin)
    return {"user":user,"token":token,"uid":uid,"password":support.user_password}


def enrolled(admin):
    fixture=create_account(admin)
    setup=support.call("/auth/totp/setup",fixture["token"],json={"password":fixture["password"],"purpose":"enable"})
    enrolled_at=int(time.time())
    support.call("/auth/totp/confirm",fixture["token"],json={
        "setup_ticket":setup["setup_ticket"],"acknowledged":True,"code":pyotp.TOTP(setup["seed"]).at(enrolled_at),
    })
    fixture.update(seed=setup["seed"],codes=setup["backup_codes"],enrolled_step=enrolled_at//30)
    return fixture


def login(page,fixture,password=None,backup=None):
    page.get_by_placeholder("admin").fill(fixture["user"])
    page.locator("input[type=password]").fill(password or fixture["password"])
    page.locator("input[type=password]").press("Enter")
    if backup is not None:
        expect(page.get_by_text("Двухфакторная аутентификация",exact=True)).to_be_visible()
        page.get_by_label("Способ подтверждения").select_option("backup")
        page.get_by_label("Резервный код 2FA",exact=True).fill(backup)
        page.get_by_role("button",name="Подтвердить вход",exact=True).click()
    expect(page.locator("[data-profile-menu]")).to_be_visible()


def activate(page,locator):
    (locator.tap if page.evaluate("matchMedia('(pointer:coarse)').matches") else locator.click)()


def security(page):
    activate(page,page.locator("[data-profile-menu]"))
    root=page.locator('aside[data-profile-screen]')
    activate(page,root.locator('[data-profile-section="privacy"]'))
    expect(root).to_have_attribute("data-profile-screen","privacy")
    expect(root.locator("[data-security-part]")).to_have_count(5)
    assert root.locator("[data-security-part]").evaluate_all("els=>els.map(e=>e.dataset.securityPart)")==[
        "privacy","password","totp","sessions","blocked"
    ]
    expect(root.get_by_role("region",name="Коды восстановления пароля",exact=True)).to_be_visible()
    expect(root.get_by_role("region",name="Двухфакторная аутентификация",exact=True)).to_be_visible()
    expect(root.get_by_role("form",name="Изменить пароль",exact=True)).to_have_count(0)
    return root


def password_form(page,root):
    activate(page,root.locator('[data-profile-section="password"]'))
    expect(root).to_have_attribute("data-profile-screen","password")
    back=root.get_by_role("button",name="Изменить пароль — Назад к безопасности",exact=True)
    expect(back).to_be_focused()
    form=root.get_by_role("form",name="Изменить пароль",exact=True)
    expect(form).to_be_visible()
    fields=[form.get_by_label(label,exact=True) for label in FIELDS]
    for field,autocomplete in zip(fields,("current-password","new-password","new-password")):
        expect(field).to_have_value("")
        expect(field).to_have_attribute("type","password")
        expect(field).to_have_attribute("autocomplete",autocomplete)
    expect(form.get_by_role("button",name="Изменить пароль",exact=True)).to_be_disabled()
    return form,fields,back


def new_page(browser,viewport,device=None):
    page=browser.new_page(**(device or {"viewport":viewport}))
    page.set_default_timeout(12000)
    page.goto(support.WEB)
    axe=Path(os.environ.get("QA_VISUAL_AXE",str(Path.home()/".cache/messenger-local-qa/npm/node_modules/axe-core/axe.min.js")))
    if axe.is_file():
        page.add_script_tag(path=str(axe))
    elif os.getenv("QA_SECURITY_MATRIX")=="1":
        raise RuntimeError("Pinned axe-core required for security matrix")
    return page


def assert_cleared(fields):
    for field in fields:
        expect(field).to_have_value("")
        expect(field).to_have_attribute("type","password")


def fill(fields,old,new,confirmation=None):
    for field,value in zip(fields,(old,new,new if confirmation is None else confirmation)):
        field.fill(value)


def request_is_bearer_only(request):
    headers=request.all_headers()
    assert "authorization" in headers
    assert "cookie" not in headers


def plain(browser,fixture,label,viewport,device=None,accents=False,extra=False,flag=True):
    page=new_page(browser,viewport,device)
    errors=[]
    posts=[]
    page.on("pageerror",lambda e:errors.append(str(e)))
    page.on("request",lambda r:posts.append(r.url) if r.url.endswith(PATH) and r.method=="POST" else None)
    try:
        login(page,fixture)
        root=security(page)
        totp=root.get_by_role("region",name="Двухфакторная аутентификация",exact=True)
        expect(totp.get_by_text("2FA выключена",exact=True)).to_be_visible()
        if flag:
            expect(totp.get_by_role("button",name="Включить 2FA",exact=True)).to_be_visible()
        else:
            expect(totp.get_by_role("button",name="Включить 2FA",exact=True)).to_have_count(0)
            expect(totp.get_by_text("Администратор сервера пока не разрешил подключение 2FA.",exact=True)).to_be_visible()
        audit(page,root)
        screenshot(page,label,"security-root")
        if not flag:
            totp.scroll_into_view_if_needed()
            screenshot(page,label,"enrollment-disabled-hint")
        form,fields,back=password_form(page,root)
        audit(page,root)
        screenshot(page,label,"password-empty")
        secret="unsaved-"+uuid.uuid4().hex
        fill(fields,secret,secret)
        for label_text,field in zip(FIELDS,fields):
            toggle=form.get_by_role("button",name=f"Показать пароль — {label_text}",exact=True)
            expect(toggle).to_have_attribute("aria-controls",field.get_attribute("id"))
            expect(toggle.locator("svg")).to_have_count(1)
            toggle.press("Enter")
            expect(field).to_have_attribute("type","text")
            hide=form.get_by_role("button",name=f"Скрыть пароль — {label_text}",exact=True)
            expect(hide).to_have_attribute("aria-pressed","true")
            hide.press("Enter")
            expect(field).to_have_attribute("type","password")
        assert page.evaluate("(secret)=>!JSON.stringify([localStorage,sessionStorage]).includes(secret)",secret)
        fields[-1].press("Escape")
        expect(root).to_have_attribute("data-profile-screen","privacy")
        expect(root.locator('[data-profile-section="password"]')).to_be_focused()
        form,fields,back=password_form(page,root)
        fill(fields,secret,secret)
        # Direct avatar exit also unmounts and discards all typed values.
        activate(page,page.locator("[data-profile-menu]"))
        root=security(page)
        form,fields,back=password_form(page,root)
        assert not posts

        if extra:
            # Loading and failure are not equivalent to no factor. Only the
            # actual retried status can enable submission.
            back.press("Enter")
            held=[]
            page.route("**/auth/totp",lambda route:held.append(route),times=1)
            form,fields,back=password_form(page,root)
            fill(fields,fixture["password"],"different-password-65")
            expect(form.get_by_role("button",name="Изменить пароль",exact=True)).to_be_disabled()
            assert held
            held[0].fulfill(status=503,json={"detail":"Unavailable"})
            expect(form.get_by_role("button",name="Повторить проверку 2FA")).to_be_visible()
            expect(form.get_by_role("button",name="Изменить пароль",exact=True)).to_be_disabled()
            page.unroute("**/auth/totp")
            form.get_by_role("button",name="Повторить проверку 2FA").click()
            expect(form.get_by_role("button",name="Изменить пароль",exact=True)).to_be_enabled()
            back.press("Enter")
            form,fields,back=password_form(page,root)

        new="password-65-"+uuid.uuid4().hex
        fill(fields,fixture["password"],new,new+"x")
        activate(page,form.get_by_role("button",name="Изменить пароль",exact=True))
        expect(form.get_by_role("alert")).to_have_text("Пароли не совпадают")
        assert not posts
        fill(fields,fixture["password"],"😀"*19)
        activate(page,form.get_by_role("button",name="Изменить пароль",exact=True))
        expect(form.get_by_role("alert")).to_have_text("Пароль: минимум 12 символов Unicode, максимум 72 байта UTF-8")
        assert not posts
        fill(fields,"incorrect-old",new)
        with page.expect_response(lambda r:r.url.endswith(PATH)) as wrong:
            activate(page,form.get_by_role("button",name="Изменить пароль",exact=True))
        assert wrong.value.status==400
        request_is_bearer_only(wrong.value.request)
        expect(form.get_by_role("alert")).to_have_text("Неверный текущий пароль")
        assert_cleared(fields)
        audit(page,root)
        screenshot(page,label,"password-error-empty")
        if extra:
            # Aborted transport is uncertain, not a credential retry. The
            # original password still works on this intentionally aborted
            # test request, checked explicitly before continuing.
            page.route("**/auth/change-password",lambda route:route.abort("failed"),times=1)
            fill(fields,fixture["password"],new)
            activate(page,form.get_by_role("button",name="Изменить пароль",exact=True))
            expect(form.get_by_role("alert")).to_have_text("Не удалось подтвердить смену пароля. Проверьте вход заново перед повтором.")
            assert_cleared(fields)
            assert len(posts)==2
            assert support.call("/auth/login",json={"username":fixture["user"],"password":fixture["password"]})["access_token"]

        # Verify actual theme/accent controls and narrow password screen
        # contrast at every accent/explicit theme pair.
        back.press("Enter")
        root.locator("[data-profile-back]").press("Enter")
        if accents:
            for theme,theme_name in (("dark","Тёмная"),("light","Светлая")):
                for accent,accent_name in ACCENTS:
                    activate(page,root.locator('[data-profile-section="settings"]'))
                    if page.locator("html").get_attribute("data-theme")!=theme:
                        root.get_by_role("button",name=theme_name,exact=True).click()
                    root.get_by_role("group",name="Цветовой акцент").get_by_role("button",name=accent_name,exact=True).click()
                    expect(page.locator("html")).to_have_attribute("data-accent",accent)
                    verify_colors(page)
                    root.locator("[data-profile-back]").press("Enter")
                    activate(page,root.locator('[data-profile-section="privacy"]'))
                    form,fields,back=password_form(page,root)
                    audit(page,root)
                    assert page.evaluate("document.documentElement.scrollWidth <= document.documentElement.clientWidth")
                    back.press("Enter")
                    root.locator("[data-profile-back]").press("Enter")
            print(f"{label}: all 16 theme/accent password views audited",flush=True)
        activate(page,root.locator('[data-profile-section="settings"]'))
        if page.locator("html").get_attribute("data-theme")!="dark":
            root.get_by_role("button",name="Тёмная",exact=True).click()
        root.get_by_label("Язык",exact=True).select_option("en")
        root.locator("[data-profile-back]").press("Enter")
        activate(page,root.locator('[data-profile-section="privacy"]'))
        expect(root.get_by_role("region",name="Password recovery codes",exact=True)).to_be_visible()
        if not flag:
            expect(root.get_by_text("The server administrator has not enabled new 2FA enrollment.",exact=True)).to_be_visible()
        activate(page,root.locator('[data-profile-section="password"]'))
        form=root.get_by_role("form",name="Change password",exact=True)
        expect(form).to_be_visible()
        fields=[form.get_by_label(name,exact=True) for name in ("Enter current password","Enter new password","Repeat new password")]
        assert_cleared(fields)
        audit(page,root)
        screenshot(page,label,"password-en-dark")
        fill(fields,fixture["password"],new)
        submit=form.get_by_role("button",name="Change password",exact=True)
        expect(submit).to_be_enabled()
        with page.expect_response(lambda r:r.url.endswith(PATH)) as changed:
            if extra:
                # Two real submit events in the same JS tick: only one
                # network mutation may leave the dedicated component.
                form.evaluate("el=>{for(let i=0;i<2;++i)el.dispatchEvent(new Event('submit',{bubbles:true,cancelable:true}))}")
            else:
                activate(page,submit)
        assert changed.value.status==204
        request_is_bearer_only(changed.value.request)
        assert changed.value.request.post_data_json=={"old_password":fixture["password"],"new_password":new}
        expect(page.get_by_placeholder("admin")).to_be_visible()
        assert page.evaluate("localStorage.getItem('msng_token')") is None
        assert len(posts)==(3 if extra else 2),posts
        # Revocation of the previous access and refresh is server authority.
        response=support.api.get("/users/me",headers={"Authorization":"Bearer "+fixture["token"]})
        assert response.status_code==401
        result=page.evaluate("async()=> (await fetch('/api/v1/auth/refresh',{method:'POST',credentials:'include'})).status")
        assert result==401
        page.get_by_placeholder("admin").fill(fixture["user"])
        page.locator("input[type=password]").fill(new)
        page.locator("input[type=password]").press("Enter")
        expect(page.locator("[data-profile-menu]")).to_be_visible()
        fixture["password"]=new
        fixture["token"]=page.evaluate("localStorage.getItem('msng_token')")
        assert not errors,errors
    finally:
        page.close()


def factor_case(browser,fixture,label,viewport,device=None,flag=True,last=False,valid_totp=False):
    page=new_page(browser,viewport,device)
    errors=[]
    requests=[]
    page.on("pageerror",lambda e:errors.append(str(e)))
    page.on("request",lambda r:requests.append(r.url))
    try:
        login(page,fixture,backup=fixture["codes"][0])
        root=security(page)
        panel=root.get_by_role("region",name="Двухфакторная аутентификация",exact=True)
        expect(panel.get_by_text("2FA включена",exact=True)).to_be_visible()
        for label_text in ("Заменить аутентификатор","Обновить резервные коды 2FA","Отключить 2FA"):
            expect(panel.get_by_role("button",name=label_text,exact=True)).to_be_visible()
        if not flag:
            expect(panel.get_by_text("Администратор сервера пока не разрешил подключение 2FA.",exact=True)).to_have_count(0)
            panel.scroll_into_view_if_needed()
            screenshot(page,label,"enrollment-disabled-existing-controls")
        if last:
            # Guarded existing fixture removes only the preceding synthetic
            # backup rows without bypassing any rate limit or login path.
            with ThreadPoolExecutor(max_workers=1) as pool:
                pool.submit(lambda:asyncio.run(leave_only_final_code(fixture["uid"],fixture["user"],fixture["codes"][-1]))).result()
        form,fields,back=password_form(page,root)
        method=form.get_by_role("combobox",name="Способ подтверждения",exact=True)
        expect(method).to_be_visible()
        expect(form.get_by_text("Последний резервный код 2FA предназначен только для восстановления при входе.",exact=True)).to_be_visible()
        audit(page,root)
        screenshot(page,label,"factor-password-empty")
        new="factor-65-"+uuid.uuid4().hex
        fill(fields,fixture["password"],new)
        submit=form.get_by_role("button",name="Изменить пароль",exact=True)
        expect(submit).to_be_disabled()
        method.select_option("backup")
        code=form.get_by_label("Резервный код 2FA",exact=True)
        code.fill(fixture["codes"][-1] if last else fixture["codes"][1])
        back.press("Enter")
        form,fields,back=password_form(page,root)
        expect(form.get_by_role("combobox",name="Способ подтверждения",exact=True)).to_have_value("totp")
        expect(form.get_by_label("Код аутентификатора",exact=True)).to_have_value("")
        fill(fields,fixture["password"],new)
        if last:
            form.get_by_role("combobox",name="Способ подтверждения",exact=True).select_option("backup")
            form.get_by_label("Резервный код 2FA",exact=True).fill(fixture["codes"][-1])
        else:
            otp=pyotp.TOTP(fixture["seed"])
            wrong=next(f"{i:06d}" for i in range(10) if f"{i:06d}" not in [otp.at(time.time()+offset) for offset in (-30,0,30)])
            form.get_by_label("Код аутентификатора",exact=True).fill(wrong)
        with page.expect_response(lambda r:r.url.endswith(PATH)) as invalid:
            activate(page,form.get_by_role("button",name="Изменить пароль",exact=True))
        assert invalid.value.status==401
        request_is_bearer_only(invalid.value.request)
        assert not any(url.endswith("/auth/refresh") for url in requests)
        expect(form.get_by_role("alert")).to_be_visible()
        assert_cleared(fields)
        expect(form.get_by_label("Код аутентификатора",exact=True)).to_have_value("")
        if last:
            # Last code must be left intact for the recovery-only login path.
            token=page.evaluate("localStorage.getItem('msng_token')")
            data=support.call("/auth/totp",token,"GET")
            assert data["backup_count"]==1 and data["last_backup_recovery_only"] is True
            assert support.call("/users/me",token,"GET")["id"]==fixture["uid"]
            print(f"{label}: final backup rejected as fresh factor, still recovery-only",flush=True)
            return
        fill(fields,fixture["password"],new)
        if valid_totp:
            # Fresh actual time step; never replay the enrollment OTP.
            while int(time.time())//30<=fixture["enrolled_step"]:
                time.sleep(min(0.5,max(0.05,30-time.time()%30)))
            valid=pyotp.TOTP(fixture["seed"]).now()
            form.get_by_label("Код аутентификатора",exact=True).fill(valid)
            method_name="totp"
        else:
            form.get_by_role("combobox",name="Способ подтверждения",exact=True).select_option("backup")
            valid=fixture["codes"][1]
            form.get_by_label("Резервный код 2FA",exact=True).fill(valid)
            method_name="backup"
        with page.expect_response(lambda r:r.url.endswith(PATH)) as changed:
            activate(page,form.get_by_role("button",name="Изменить пароль",exact=True))
        assert changed.value.status==204
        request_is_bearer_only(changed.value.request)
        assert changed.value.request.post_data_json=={
            "old_password":fixture["password"],"new_password":new,"mfa_method":method_name,"mfa_code":valid
        }
        expect(page.get_by_placeholder("admin")).to_be_visible()
        assert page.evaluate("localStorage.getItem('msng_token')") is None
        login(page,fixture,password=new,backup=fixture["codes"][2])
        assert support.call("/auth/totp",page.evaluate("localStorage.getItem('msng_token')"),"GET")["enabled"] is True
        fixture["password"]=new
        assert not errors,errors
        print(f"{label}: actual wrong/valid fresh {method_name} factor, 204 revocation and enabled login",flush=True)
    finally:
        page.close()


def late_cookie(browser,old,new_account):
    context=browser.new_context(viewport={"width":1366,"height":768})
    page=context.new_page()
    page.set_default_timeout(12000)
    page.goto(support.WEB)
    held=[]
    try:
        login(page,old)
        root=security(page)
        form,fields,_=password_form(page,root)
        new_password="late-65-"+uuid.uuid4().hex
        fill(fields,old["password"],new_password)
        def delay(route):
            request_is_bearer_only(route.request)
            response=route.fetch()
            assert response.status==204
            assert "refresh_token=" in response.headers.get("set-cookie","")
            held.append((route,response))
        page.route("**/auth/change-password",delay)
        form.get_by_role("button",name="Изменить пароль",exact=True).click()
        # Real backend committed before the response reaches the original
        # page. The revoke websocket normally signs out the old session.
        expect(page.get_by_placeholder("admin")).to_be_visible(timeout=16000)
        assert len(held)==1
        other=context.new_page()
        other.set_default_timeout(12000)
        other.goto(support.WEB)
        login(other,new_account)
        def cookie():
            values=[c["value"] for c in page.context.cookies() if c["name"]=="refresh_token"]
            assert len(values)==1
            return values[0]
        before=cookie()
        # Fulfill the actually returned Set-Cookie deletion after the newer
        # login. credentials:omit must prevent the browser applying it.
        held[0][0].fulfill(response=held[0][1])
        page.unroute("**/auth/change-password")
        assert cookie()==before
        assert other.evaluate("localStorage.getItem('msng_token')") is not None
        refreshed=other.evaluate("async()=> (await fetch('/api/v1/auth/refresh',{method:'POST',credentials:'include'})).status")
        assert refreshed==200
        other.close()
        print("PASS actual delayed password 204/Set-Cookie cannot erase newer refresh cookie; refresh HTTP200",flush=True)
    finally:
        context.close()


def cleanup(admin,fixtures):
    # Synthetic accounts only; avoid further factor attempts just for cleanup.
    require_local_qa(os.environ)
    for fixture in fixtures:
        assert fixture["user"].startswith("qa_")
        support.call(f"/admin/users/{fixture['uid']}/active",admin,"PATCH",json={"active":False})


def main():
    require_local_qa(os.environ)
    admin=support.call("/auth/login",json={"username":"admin","password":os.environ["ADMIN_PASSWORD"]})["access_token"]
    fixtures=[]
    try:
        with sync_playwright() as pw:
            profiles=[("chromium",{"width":1366,"height":768},None)]
            if os.getenv("QA_SECURITY_MATRIX")=="1":
                for width,height in ((360,780),(320,640)):
                    viewport={"width":width,"height":height}
                    profiles.append(("chromium",viewport,{**pw.devices["Pixel 7"],"viewport":viewport}))
                profiles.extend([("firefox",{"width":1366,"height":768},None),("webkit",{"width":1366,"height":768},None),("webkit",None,pw.devices["iPhone 13"])])
            for engine,viewport,device in profiles:
                fixture=create_account(admin)
                fixtures.append(fixture)
                label=f"{engine}-{viewport['width'] if viewport else 'iphone13'}"
                browser=getattr(pw,engine).launch(**({"executable_path":os.environ["CHROMIUM_PATH"]} if engine=="chromium" and os.getenv("CHROMIUM_PATH") else {}))
                try:
                    plain(browser,fixture,label,viewport,device,engine=="chromium" and viewport["width"]==320,
                          engine=="chromium" and viewport["width"]==1366)
                    print(f"PASS {label}: password order/empty/autocomplete/clear/validation/204",flush=True)
                    if engine=="chromium" and viewport["width"]==1366:
                        f=enrolled(admin)
                        fixtures.append(f)
                        factor_case(browser,f,label,viewport,device)
                        last=enrolled(admin)
                        fixtures.append(last)
                        factor_case(browser,last,label+"-last",viewport,device,last=True)
                        old=create_account(admin)
                        other=create_account(admin)
                        fixtures.extend([old,other])
                        late_cookie(browser,old,other)
                    if engine=="webkit" and device:
                        f=enrolled(admin)
                        fixtures.append(f)
                        factor_case(browser,f,label,viewport,device,valid_totp=True)
                finally:
                    browser.close()
    finally:
        cleanup(admin,fixtures)


# The dedicated external runner changes only disposable API worker settings.
# Fixtures are created before restart and stay in the runner process memory.
def prepare_off_fixtures(admin):
    return [create_account(admin),enrolled(admin)]


def check_off_fixtures(admin,fixtures):
    require_local_qa(os.environ)
    try:
        with sync_playwright() as pw:
            browser=pw.chromium.launch(executable_path=os.environ.get("CHROMIUM_PATH"))
            try:
                viewport={"width":320,"height":640}
                device={**pw.devices["Pixel 7"],"viewport":viewport}
                plain(browser,fixtures[0],"enrollment-off-plain",viewport,device,flag=False)
                factor_case(browser,fixtures[1],"enrollment-off-enabled",viewport,device,flag=False)
                print("PASS actual enrollment OFF: disabled hint, enabled account management and fresh factor retained",flush=True)
            finally:
                browser.close()
    finally:
        cleanup(admin,fixtures)


if __name__=="__main__":
    main()
