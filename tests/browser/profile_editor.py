"""Profile card/96px photo editor, real uploads, conditional saves and session guards."""
import io
import os
import re
from pathlib import Path

from PIL import Image
from playwright.sync_api import expect, sync_playwright

from tests.browser.appearance_accents import ACCENTS, verify_colors
from tests.browser.profile_navigation import audit, screenshot
from tests.browser.support import WEB, account, call, cleanup_users, photo, user_password
from tests.local.guard import require_local_qa


def image_bytes(color):
    data=io.BytesIO()
    Image.new("RGB",(48,48),color).save(data,format="PNG")
    return data.getvalue()


def sign_in_page(page,user):
    page.get_by_placeholder("admin").fill(user)
    page.locator("input[type=password]").fill(user_password)
    page.get_by_role("button",name="Войти",exact=True).click()
    expect(page.locator('[data-profile-menu]')).to_be_visible()


def exercise(browser, user, token, other_user, other_token, label, viewport, device=None, accents=False, late=False):
    page=browser.new_page(**(device or {"viewport":viewport}))
    page.set_default_timeout(12000)
    touch=bool(device and device.get("has_touch"))
    errors=[]
    writes=[]
    page.on("pageerror",lambda e:errors.append(str(e)))
    page.on("request",lambda r:writes.append((r.method,r.url)) if r.method in ("POST","PATCH","DELETE") and "/users/me" in r.url else None)

    def activate(locator):
        (locator.tap if touch else locator.click)()

    def notice(text):
        live=page.get_by_role("status").filter(has_text=re.compile("^"+re.escape(text)+"$"))
        expect(live).to_have_count(1)
        expect(live).to_be_visible()
        expect(live).to_have_attribute("aria-live","polite")
        assert live.evaluate("el=>getComputedStyle(el).pointerEvents")=="none"

    try:
        page.goto(WEB)
        sign_in_page(page,user)
        axe=Path(os.environ.get("QA_VISUAL_AXE",str(Path.home()/".cache/messenger-local-qa/npm/node_modules/axe-core/axe.min.js")))
        if axe.is_file():
            page.add_script_tag(path=str(axe))
        elif os.getenv("QA_PROFILE_MATRIX")=="1":
            raise RuntimeError("Pinned axe-core required for profile editor matrix")
        sidebar=page.locator('aside[data-profile-screen]')
        card=sidebar.locator('[data-profile-section="editProfile"]')
        avatar=page.locator('[data-profile-menu]')
        file_input=sidebar.locator('input[type=file]')
        camera=sidebar.locator('[data-profile-camera]')
        edit_photo=sidebar.locator('[class*="_editAvatar_"]')
        save=sidebar.get_by_role("button",name="Сохранить",exact=True)
        status=sidebar.get_by_label("Статус",exact=True)
        name=sidebar.get_by_label("Имя",exact=True)
        dialog=page.get_by_role("dialog",name="Фото профиля",exact=True)
        activate(avatar)
        expect(card).to_have_accessible_name(re.compile("Редактировать профиль"))
        expect(card).to_contain_text(user)
        expect(file_input).to_have_count(0)
        expect(sidebar.locator("[data-build-version]")).to_have_count(0)
        expect(sidebar.locator('[data-profile-section="sessions"]')).to_have_count(0)
        audit(page,sidebar)
        screenshot(page,label,"editor-root")
        activate(card)
        expect(sidebar).to_have_attribute("data-profile-screen","editProfile")
        expect(sidebar.locator("[data-profile-back]")).to_be_focused()
        assert edit_photo.bounding_box()["width"]==96 and edit_photo.bounding_box()["height"]==96
        assert camera.bounding_box()["width"]>=44 and camera.bounding_box()["height"]>=44
        expect(camera).to_have_accessible_name("Добавить фото")
        expect(save).to_be_disabled()
        name.fill(f" {user} ")
        status.fill("   ")
        expect(save).to_be_disabled()
        status.fill("  Profile navigation QA status  ")
        expect(save).to_be_enabled()
        assert not any(method=="PATCH" for method,_ in writes)
        audit(page,sidebar)
        screenshot(page,label,"editor-empty")
        # Menu accessibility, actual keyboard/touch and Escape returns camera.
        activate(camera)
        expect(dialog).to_be_visible()
        expect(dialog.get_by_role("button",name="Загрузить новое",exact=True)).to_be_visible()
        expect(dialog.get_by_role("button",name="Удалить",exact=True)).to_have_count(0)
        audit(page,dialog)
        screenshot(page,label,"editor-camera-menu")
        page.keyboard.press("Escape")
        expect(dialog).to_have_count(0)
        expect(camera).to_be_focused()
        expect(sidebar).to_have_attribute("data-profile-screen","editProfile")

        # Invalid selection rejected before upload; corrupt image rejected by
        # the real server, without disturbing unsaved text or profile photo.
        file_input.set_input_files({"name":"bad.txt","mimeType":"text/plain","buffer":b"bad"})
        notice("Выберите непустое изображение поддерживаемого формата")
        assert not any(method=="POST" and url.endswith("/users/me/avatar") for method,url in writes)
        with page.expect_response(lambda r:r.url.endswith("/users/me/avatar") and r.request.method=="POST") as bad:
            file_input.set_input_files({"name":"bad.png","mimeType":"image/png","buffer":b"not an image"})
        assert bad.value.status in (400,415)
        notice("Не удалось прочитать изображение")
        expect(camera).to_be_enabled()
        assert call("/users/me",token,"GET")["avatar_id"] is None
        expect(status).to_have_value("  Profile navigation QA status  ")
        expect(save).to_be_enabled()

        def upload(png):
            activate(camera)
            expect(dialog).to_be_visible()
            with page.expect_file_chooser() as chooser:
                activate(dialog.get_by_role("button",name="Загрузить новое",exact=True))
            with page.expect_response(lambda r:r.url.endswith("/users/me/avatar") and r.request.method=="POST") as sent:
                chooser.value.set_files({"name":"me.png","mimeType":"image/png","buffer":png})
            assert sent.value.status==201
            expect(camera).to_have_accessible_name("Сменить фото")
            expect(camera).to_be_enabled()
            expect(edit_photo.locator("img")).to_be_visible()
            expect(avatar.locator("img")).to_be_visible()
            notice("Аватар обновлён")
            actual=sent.value.json()
            assert call("/users/me",token,"GET")["avatar_id"]==actual["id"]
            return actual["id"]

        first=upload(photo.getvalue())
        second=upload(image_bytes("orange"))
        assert first!=second
        expect(page.get_by_text("Аватар обновлён",exact=True)).to_have_count(1)
        expect(page.get_by_text("Не удалось прочитать изображение",exact=True)).to_have_count(0)
        expect(save).to_be_enabled()
        expect(status).to_have_value("  Profile navigation QA status  ")
        audit(page,sidebar)
        screenshot(page,label,"editor-photo")

        def remove(accept, expected):
            activate(camera)
            expect(dialog).to_be_visible()
            page.once("dialog",lambda d:d.accept() if accept else d.dismiss())
            if accept:
                with page.expect_response(lambda r:"/users/me/avatar/" in r.url and r.request.method=="DELETE") as deleted:
                    activate(dialog.get_by_role("button",name="Удалить",exact=True))
                assert deleted.value.status==204
                notice("Фото профиля удалено")
            else:
                activate(dialog.get_by_role("button",name="Удалить",exact=True))
            expect(camera).to_be_enabled()
            assert call("/users/me",token,"GET")["avatar_id"]==expected

        remove(False,second)
        assert not any(method=="DELETE" for method,_ in writes),writes
        remove(True,first)  # Previous avatar is the existing server behavior.
        expect(edit_photo.locator("img")).to_be_visible()
        remove(True,None)
        expect(page.get_by_text("Фото профиля удалено",exact=True)).to_have_count(1)
        expect(edit_photo.locator("img")).to_have_count(0)
        expect(camera).to_have_accessible_name("Добавить фото")
        expect(status).to_have_value("  Profile navigation QA status  ")
        assert not any(method=="PATCH" for method,_ in writes)

        # Real duplicate-name error retains the form; a valid save sends only
        # the normalized edited values and restores focus to the root card.
        name.fill(other_user)
        with page.expect_response(lambda r:r.url.endswith("/users/me") and r.request.method=="PATCH") as rejected:
            activate(save)
        assert rejected.value.status==409
        notice("Имя уже занято")
        expect(status).to_have_value("  Profile navigation QA status  ")
        expect(save).to_be_enabled()
        name.fill(f"{user}_changed")
        with page.expect_response(lambda r:r.url.endswith("/users/me") and r.request.method=="PATCH") as saved:
            activate(save)
        assert saved.value.status==200
        assert saved.value.request.post_data_json=={"username":f"{user}_changed","status":"Profile navigation QA status"}
        expect(card).to_be_focused()
        notice("Сохранено")
        expect(card).to_contain_text(f"{user}_changed")
        expect(card).to_contain_text("Profile navigation QA status")
        screenshot(page,label,"editor-saved-root")
        activate(card)
        expect(save).to_be_disabled()
        expect(status).to_have_value("Profile navigation QA status")
        sidebar.locator("[data-profile-back]").press("Enter")
        activate(sidebar.locator('[data-profile-section="about"]'))
        expect(sidebar.locator("[data-build-version]")).to_be_visible()
        sidebar.locator("[data-profile-back]").press("Enter")

        # Verify the real appearance controls and the photo editor for each
        # accent/theme pair at the narrowest touch viewport.
        if accents:
            for theme,theme_label in (("dark","Тёмная"),("light","Светлая")):
                for accent,accent_label in ACCENTS:
                    activate(sidebar.locator('[data-profile-section="settings"]'))
                    if page.locator("html").get_attribute("data-theme")!=theme:
                        sidebar.get_by_role("button",name=theme_label,exact=True).click()
                    sidebar.get_by_role("group",name="Цветовой акцент").get_by_role("button",name=accent_label,exact=True).click()
                    expect(page.locator("html")).to_have_attribute("data-accent",accent)
                    verify_colors(page)
                    sidebar.locator("[data-profile-back]").press("Enter")
                    activate(card)
                    audit(page,sidebar)
                    assert camera.bounding_box()["width"]>=44
                    assert page.evaluate("document.documentElement.scrollWidth <= document.documentElement.clientWidth")
                    sidebar.locator("[data-profile-back]").press("Enter")
            print(f"{label}: all 16 theme/accent photo surfaces audited",flush=True)
        activate(sidebar.locator('[data-profile-section="settings"]'))
        if page.locator("html").get_attribute("data-theme")!="dark":
            sidebar.get_by_role("button",name="Тёмная",exact=True).click()
        sidebar.get_by_label("Язык",exact=True).select_option("en")
        sidebar.locator("[data-profile-back]").press("Enter")
        expect(card).to_have_accessible_name(re.compile("Edit profile"))
        activate(card)
        expect(camera).to_have_accessible_name("Add photo")
        expect(sidebar.get_by_role("button",name="Save",exact=True)).to_be_disabled()
        audit(page,sidebar)
        screenshot(page,label,"editor-en-dark")
        activate(camera)
        expect(page.get_by_role("dialog",name="Profile photo",exact=True).get_by_role("button",name="Upload new",exact=True)).to_be_visible()
        page.keyboard.press("Escape")
        expect(camera).to_be_focused()

        if late:
            # Hold one real successful server response; user logs out and
            # logs in as a different synthetic account before it resolves.
            page.evaluate("""()=>{const original=window.fetch;
              window.fetch=async function(url,options){
                if(String(url).endsWith('/users/me/avatar')&&options?.method==='POST'){
                  window.fetch=original;
                  const response=await original.call(this,url,options);
                  window.__profileHeldStatus=response.status;
                  await new Promise(resolve=>window.__releaseProfile=resolve);
                  return response;
                }
                return original.apply(this,arguments);
              };
            }""")
            file_input.set_input_files({"name":"late.png","mimeType":"image/png","buffer":image_bytes("purple")})
            page.wait_for_function("window.__profileHeldStatus===201")
            activate(avatar)
            activate(avatar)
            activate(sidebar.get_by_role("button",name="Sign out",exact=True))
            expect(page.get_by_placeholder("admin")).to_be_visible()
            page.get_by_placeholder("admin").fill(other_user)
            page.locator("input[type=password]").fill(user_password)
            page.locator("input[type=password]").press("Enter")
            expect(avatar).to_be_visible()
            page.evaluate("window.__releaseProfile()")
            activate(avatar)
            expect(card).to_contain_text(other_user)
            activate(card)
            expect(camera).to_have_accessible_name("Add photo")
            expect(sidebar.get_by_label("Name",exact=True)).to_have_value(other_user)
            assert call("/users/me",other_token,"GET")["avatar_id"] is None
            assert call("/users/me",token,"GET")["avatar_id"] is not None
            print(f"{label}: late real avatar response cannot overwrite new session",flush=True)
        assert not errors,errors
    except Exception:
        screenshot(page,label,"editor-failure")
        raise
    finally:
        page.close()


def main():
    require_local_qa(os.environ)
    admin=call("/auth/login",json={"username":"admin","password":os.environ["ADMIN_PASSWORD"]})["access_token"]
    try:
        with sync_playwright() as pw:
            profiles=[("chromium",{"width":1366,"height":768},None)]
            if os.getenv("QA_PROFILE_MATRIX")=="1":
                for width,height in ((360,780),(320,640)):
                    viewport={"width":width,"height":height}
                    profiles.append(("chromium",viewport,{**pw.devices["Pixel 7"],"viewport":viewport}))
                profiles.extend([("firefox",{"width":1366,"height":768},None),("webkit",{"width":1366,"height":768},None),("webkit",None,pw.devices["iPhone 13"])])
            for engine,viewport,device in profiles:
                user,token,_=account(admin)
                other,other_token,_=account(admin)
                label=f"{engine}-{viewport['width'] if viewport else 'iphone13'}"
                browser=getattr(pw,engine).launch(**({"executable_path":os.environ["CHROMIUM_PATH"]} if engine=="chromium" and os.getenv("CHROMIUM_PATH") else {}))
                try:
                    exercise(browser,user,token,other,other_token,label,viewport,device,
                             engine=="chromium" and viewport["width"]==320,
                             engine=="chromium" and viewport["width"]==1366)
                    print(f"PASS {label}: profile card, photo CRUD, errors, conditional save, focus, translations",flush=True)
                finally:
                    browser.close()
    finally:
        cleanup_users()


if __name__=="__main__":
    main()
