"""Actual session controls, version evidence and bilingual canonical release notes."""
import base64
import hashlib
import json
import os
import re
from pathlib import Path

import httpx
from playwright.sync_api import expect, sync_playwright

from tests.browser.active_sessions import session_id
from tests.browser.appearance_accents import ACCENTS, verify_colors
from tests.browser.profile_navigation import audit
from tests.browser.support import API, WEB, account, call, cleanup_users, user_password, users
from tests.local.guard import require_local_qa

ROOT=Path(__file__).resolve().parents[2]
NOTES=json.loads((ROOT/"frontend/src/changelog.generated.json").read_text(encoding="utf-8"))
RAW_HREF="/assets/changelog-"+NOTES["source_sha256"]+".txt"
SESSIONS="/auth/sessions"
NAMES={
    "ru":dict(panel="Активные сеансы",current="Это устройство",activity="Активность:",expires="Действует до:",
              refresh="Обновить список сеансов",details="Подробности сеанса",about="О приложении",
              raw="Полный журнал изменений (CHANGELOG)",technical="Технические подробности",more="Ещё версии"),
    "en":dict(panel="Active sessions",current="This device",activity="Activity:",expires="Expires:",
              refresh="Refresh sessions",details="Session details",about="About",
              raw="Full changelog (CHANGELOG)",technical="Technical details",more="More releases"),
}


def shot(page,label,name):
    if directory:=os.getenv("MESSENGER_QA_RESULTS"):
        page.screenshot(path=str(Path(directory)/f"sessions-about-{label}-{name}.png"),scale="css")


def sid(token):
    payload=token.split(".")[1]
    return json.loads(base64.urlsafe_b64decode(payload+"="*(-len(payload)%4)))["sid"]


def token_of(page):
    return page.evaluate("localStorage.getItem('msng_token')")


def current_status(token):
    return httpx.get(API+"/users/me",headers={"Authorization":"Bearer "+token},timeout=10).status_code


def opened_sessions(page,locale):
    page.locator('[data-profile-section="privacy"]').click()
    page.locator('[data-profile-section="sessions"]').click()
    panel=page.get_by_role("region",name=NAMES[locale]["panel"],exact=True)
    expect(panel.locator('[data-session-id]').first).to_be_visible()
    return panel


def back_root(page,from_sessions=False):
    page.locator('[data-profile-back]').click()
    if from_sessions:
        page.locator('[data-profile-back]').click()
    expect(page.locator('aside[data-profile-screen="profile"]')).to_be_visible()


def check_session_card(panel,session_id_value,locale,current=False):
    names=NAMES[locale]
    card=panel.locator(f'[data-session-id="{session_id_value}"]')
    expect(card).to_be_visible()
    expect(card.get_by_text(names["activity"],exact=False)).to_be_visible()
    expiry=card.get_by_text(names["expires"],exact=False)
    expect(expiry).to_be_hidden()
    summary=card.locator("summary")
    expect(summary).to_have_accessible_name(re.compile(names["details"]))
    summary.focus()
    summary.press("Enter")
    expect(card.locator("details")).to_have_attribute("open","")
    expect(expiry).to_be_visible()
    expect(summary).to_be_focused()
    if current:
        expect(card.get_by_text(names["current"],exact=True)).to_be_visible()
        expect(card.get_by_role("button")).to_have_count(0)
    return card


def check_bounds(panel):
    assert panel.evaluate("""el=>{
      const r=el.getBoundingClientRect();
      return document.documentElement.scrollWidth<=document.documentElement.clientWidth&&
        [...el.querySelectorAll('button,summary')].filter(e=>e.getClientRects().length).every(e=>{
          const b=e.getBoundingClientRect();return b.x>=r.x-1&&b.right<=r.right+1&&b.height>=43;
        });
    }""")


def fail_next_fetch(page,method,path):
    # WebKit's one-shot route interception can permit a native fetch to
    # bypass the fixture. Deliver the exact synthetic HTTP response at the
    # fetch boundary in every engine, restore immediately, and separately
    # assert actual server state plus real 204 responses on retry.
    page.evaluate("""({method,path})=>{
      const original=window.fetch;
      window.__qaSessionFailure=null;
      window.fetch=function(input,init){
        const url=new URL(typeof input==='string'||input instanceof URL?input:input.url,location.href);
        const verb=(init?.method||input?.method||'GET').toUpperCase();
        if(verb===method&&url.pathname.endsWith(path)){
          window.fetch=original;
          window.__qaSessionFailure={method,path,status:503};
          return Promise.resolve(new Response(JSON.stringify({detail:'QA simulated failure'}),{
            status:503,headers:{'Content-Type':'application/json'}
          }));
        }
        return original.call(this,input,init);
      };
    }""",{"method":method,"path":path})


def verify_failed_fetch(page,method,path):
    assert page.evaluate("window.__qaSessionFailure")=={"method":method,"path":path,"status":503}


def check_about(page,locale,release,label,full_history=False):
    names=NAMES[locale]
    page.locator('[data-profile-section="about"]').click()
    panel=page.get_by_role("region",name=names["about"],exact=True)
    expect(panel.locator('[data-release-version]')).to_have_attribute("data-release-version",release["version"])
    expect(panel.locator('[data-build-version]')).to_have_attribute("data-build-version",release["commit"])
    expect(panel.get_by_role("link",name="MIT",exact=True)).to_have_attribute("href","/LICENSE.txt")
    expect(panel.get_by_role("link",name=names["raw"],exact=True)).to_have_attribute("href",RAW_HREF)
    expect(panel.locator('a[href="/THIRD_PARTY_NOTICES.txt"]')).to_be_visible()
    expect(panel.get_by_text("Sergey Nogin (sodanoe)",exact=False)).to_be_visible()
    entries=panel.locator("[data-release-entry]")
    expect(entries).to_have_count(5)
    assert entries.evaluate_all("els=>els.map(e=>e.dataset.releaseEntry)")==[x["version"] for x in NOTES["releases"][:5]]
    latest=entries.first
    expect(latest).to_have_attribute("open","")
    summary=latest.locator("[data-release-summary]")
    expect(summary).to_have_attribute("lang",locale)
    expect(summary.locator("li")).to_have_text(NOTES["releases"][0]["summary"][locale])
    technical=latest.locator("[data-technical-notes]")
    expect(technical).not_to_have_attribute("open","")
    expect(technical.locator("li").first).to_be_hidden()
    audit(page,panel)
    shot(page,label,locale+"-about-summary")
    technical.locator("summary").focus()
    technical.locator("summary").press("Enter")
    expect(technical).to_have_attribute("open","")
    expect(technical.locator("li").first).to_be_visible()
    assert technical.locator("li").count()==sum(len(s["items"]) for s in NOTES["releases"][0]["sections"])
    expect(technical.locator("ul").first).to_have_attribute("lang","ru")
    audit(page,panel)
    shot(page,label,locale+"-about-technical")
    panel.get_by_role("button",name=names["more"],exact=True).click()
    expect(entries).to_have_count(10)
    # Older releases without curated translations remain accessible verbatim.
    historical=next((x for x in NOTES["releases"] if "summary" not in x),None)
    assert historical
    historical_entry=panel.locator(f'[data-release-entry="{historical["version"]}"]')
    while not historical_entry.count():
        panel.get_by_role("button",name=names["more"],exact=True).click()
    historical_entry.locator(":scope > summary").click()
    expect(historical_entry.locator("li").first).to_be_visible()
    expect(historical_entry.locator("ul").first).to_have_attribute("lang","ru")
    expect(historical_entry.locator("[data-release-summary]")).to_have_count(0)
    assert historical_entry.locator("li").count()==sum(len(s["items"]) for s in historical["sections"])
    audit(page,panel)
    if full_history:
        more=panel.get_by_role("button",name=names["more"],exact=True)
        while more.count():
            more.click()
        expect(entries).to_have_count(len(NOTES["releases"]))
        assert entries.evaluate_all("els=>els.map(e=>e.dataset.releaseEntry)")==[x["version"] for x in NOTES["releases"]]
        expect(technical.locator("li").first).to_be_visible()
    return panel


def main_profile(browser,user,original,extra,release,label,params,all_accents):
    page=browser.new_page(**params)
    page.set_default_timeout(12000)
    errors=[]
    writes=[]
    page.on("pageerror",lambda e: errors.append(str(e)))
    page.on("request",lambda r:writes.append((r.method,r.url)) if r.method in ("POST","DELETE") and "/auth/sessions/" in r.url else None)
    current_token=None
    try:
        page.goto(WEB)
        page.get_by_placeholder("admin").fill(user)
        page.locator('input[type=password]').fill(user_password)
        page.get_by_role("button",name="Войти",exact=True).click()
        expect(page.locator('[data-profile-menu]')).to_be_visible()
        current_token=token_of(page)
        current_sid=session_id(page)
        previous_sid,extra_sid=sid(original),sid(extra)
        page.locator('[data-profile-menu]').click()
        panel=opened_sessions(page,"ru")
        expect(panel.locator('[data-session-id]')).to_have_count(3)
        axe=Path(os.environ["QA_VISUAL_AXE"])
        assert axe.is_file(),"Pinned axe required"
        page.add_script_tag(path=str(axe))
        refresh=panel.get_by_role("button",name=NAMES["ru"]["refresh"],exact=True)
        expect(refresh.locator("svg")).to_have_count(1)
        assert not refresh.inner_text().strip()
        assert refresh.bounding_box()["width"]>=44 and refresh.bounding_box()["height"]>=44
        check_bounds(panel)
        shot(page,label,"ru-sessions")
        own=check_session_card(panel,current_sid,"ru",current=True)
        check_session_card(panel,previous_sid,"ru")
        audit(page,panel)
        shot(page,label,"ru-session-details")
        all_button=panel.get_by_role("button",name="Завершить все остальные сеансы",exact=True)
        row=panel.locator(f'[data-session-id="{previous_sid}"]')
        revoke=row.get_by_role("button",name="Завершить сеанс",exact=True)
        dialogs=[]
        def decline(dialog):
            dialogs.append(dialog.message)
            dialog.dismiss()
        page.once("dialog",decline)
        revoke.click()
        page.once("dialog",decline)
        all_button.click()
        assert len(dialogs)==2 and "другом устройстве" in dialogs[0] and "Это устройство" in dialogs[1]
        assert not writes
        assert current_status(original)==200 and current_status(extra)==200 and current_status(current_token)==200

        # A simulated transport failure is visible. The next refresh and real
        # server revocations below are not mocked and retain the actor.
        fail_next_fetch(page,"DELETE",SESSIONS+"/"+previous_sid)
        page.once("dialog",lambda dialog:dialog.accept())
        revoke.click()
        expect(panel.get_by_role("alert")).to_contain_text("Не удалось подтвердить завершение сеанса")
        verify_failed_fetch(page,"DELETE",SESSIONS+"/"+previous_sid)
        assert not writes and current_status(original)==200 and current_status(current_token)==200

        refresh.focus()
        refresh.press("Enter")
        expect(refresh).to_be_focused()
        expect(panel.locator('[data-session-id]')).to_have_count(3)
        expect(panel.get_by_role("alert")).to_have_count(0)
        # Failed list fetch has explicit retry and does not falsely show an
        # empty session list.
        fail_next_fetch(page,"GET",SESSIONS)
        refresh.click()
        expect(panel.get_by_role("alert")).to_contain_text("Не удалось загрузить список сеансов.")
        verify_failed_fetch(page,"GET",SESSIONS)
        expect(panel.locator('[data-session-id]')).to_have_count(0)
        panel.get_by_role("button",name="Повторить",exact=True).click()
        expect(panel.locator('[data-session-id]')).to_have_count(3)
        expect(panel.get_by_role("alert")).to_have_count(0)
        page.once("dialog",lambda dialog:dialog.accept())
        with page.expect_response(lambda r:r.request.method=="DELETE" and r.url.endswith(SESSIONS+"/"+previous_sid)) as response:
            revoke.click()
        assert response.value.status==204
        expect(row).to_have_count(0)
        expect(panel.locator(f'[data-session-id="{extra_sid}"]')).to_be_visible()
        assert current_status(original)==401 and current_status(extra)==200 and current_status(token_of(page))==200
        page.once("dialog",lambda dialog:dialog.accept())
        with page.expect_response(lambda r:r.request.method=="POST" and r.url.endswith(SESSIONS+"/revoke-others")) as response:
            all_button.click()
        assert response.value.status==204
        expect(panel.get_by_text("Других сеансов нет",exact=True)).to_be_visible()
        expect(own).to_be_visible()
        expect(all_button).to_be_disabled()
        assert current_status(extra)==401 and current_status(token_of(page))==200 and session_id(page)==current_sid
        assert len(writes)==2 and all(not url.endswith("/"+current_sid) for _,url in writes),writes
        audit(page,panel)
        back_root(page,True)
        expect(page.get_by_text("Другие сеансы завершены",exact=True)).to_be_hidden()
        about=check_about(page,"ru",release,label,full_history=label=="chromium-1366")
        # A newer version discovered by the running app cannot rewrite this
        # bundle's About identity or the content-addressed raw link.
        if label=="chromium-1366":
            future={"version":"99.0.0","commit":"abcdef012345"}
            page.route("**/version.json?*",lambda route:route.fulfill(json=future))
            with page.expect_response(lambda r:"/version.json?" in r.url):
                page.evaluate("window.dispatchEvent(new Event('focus'))")
            expect(about.locator('[data-release-version]')).to_have_attribute("data-release-version",release["version"])
            expect(about.get_by_role("link",name=NAMES["ru"]["raw"])).to_have_attribute("href",RAW_HREF)
            page.unroute("**/version.json?*")
        back_root(page)

        # Both themes and every accent are actual browser controls. Narrow
        # desktop/sidebar-equivalent width gets all 16 combinations; each
        # engine also audits the English detail and About surfaces.
        page.locator('[data-profile-section="settings"]').click()
        settings=page.locator('aside[data-profile-screen="settings"]')
        settings.get_by_label("Язык",exact=True).select_option("en")
        for mode,theme in (("dark","Dark"),("light","Light")):
            settings.get_by_role("button",name=theme,exact=True).click()
            group=settings.get_by_role("group",name="Color accent",exact=True)
            for key,_ in (ACCENTS if all_accents else (ACCENTS[0],)):
                # Original catalog order is stable and all full accessible
                # labels are exercised separately in settings_polish.
                index=[item[0] for item in ACCENTS].index(key)
                group.get_by_role("button").nth(index).click()
                expect(page.locator("html")).to_have_attribute("data-accent",key)
                assert verify_colors(page)
                back_root(page)
                panel=opened_sessions(page,"en")
                check_session_card(panel,current_sid,"en",current=True)
                expect(panel.get_by_role("button",name=NAMES["en"]["refresh"])).to_be_visible()
                audit(page,panel)
                check_bounds(panel)
                if key==ACCENTS[0][0]:
                    shot(page,label,"en-"+mode+"-sessions")
                back_root(page,True)
                if key==ACCENTS[0][0]:
                    check_about(page,"en",release,label+"-"+mode)
                else:
                    page.locator('[data-profile-section="about"]').click()
                    about=page.get_by_role("region",name="About",exact=True)
                    expect(about.locator('[data-release-summary=en]').first).to_be_visible()
                    audit(page,about)
                back_root(page)
                page.locator('[data-profile-section="settings"]').click()
        assert not errors,errors
    except Exception:
        shot(page,label,"failure")
        raise
    finally:
        if current_token:
            # Original registration bearer was deliberately revoked; keep
            # cleanup on the synthetic actor's still-active bearer.
            users[users.index(original)]=token_of(page) or current_token
        page.close()


def main():
    require_local_qa(os.environ)
    assert NOTES["releases"][0]["summary"]
    response=httpx.get(WEB+RAW_HREF,timeout=10).raise_for_status()
    assert response.headers["content-type"].startswith("text/plain")
    raw=response.content
    assert raw==(ROOT/"CHANGELOG.md").read_text(encoding="utf-8").encode("utf-8")
    assert hashlib.sha256(raw).hexdigest()==NOTES["source_sha256"]
    assert raw==httpx.get(WEB+"/CHANGELOG.txt",timeout=10).raise_for_status().content
    release=httpx.get(WEB+"/version.json",timeout=10).raise_for_status().json()
    assert release["version"]==NOTES["releases"][0]["version"]
    admin=call("/auth/login",json={"username":"admin","password":os.environ["ADMIN_PASSWORD"]})["access_token"]
    try:
        with sync_playwright() as pw:
            profiles=[("chromium",1366,768,None)]
            if os.getenv("QA_SESSIONS_ABOUT_MATRIX")=="1":
                profiles.extend([("chromium",360,780,"Pixel 7"),("chromium",320,640,"Pixel 7"),
                  ("firefox",1366,768,None),("webkit",1366,768,None),("webkit",390,844,"iPhone 13")])
            for engine,width,height,device in profiles:
                user,original,_=account(admin)
                extra=call("/auth/login",json={"username":user,"password":user_password})["access_token"]
                browser=getattr(pw,engine).launch(**({"executable_path":os.environ["CHROMIUM_PATH"]} if engine=="chromium" and os.getenv("CHROMIUM_PATH") else {}))
                label=f"{engine}-{width}"
                try:
                    main_profile(browser,user,original,extra,release,label,{**(pw.devices[device] if device else {}),
                        "viewport":{"width":width,"height":height},"locale":"ru-RU"},width==320)
                    print(f"PASS {label}: session details/keyboard/refresh, two cancelled confirmations, simulated503 recovery, actual204 individual/all-others and actor preserved; exact RU/EN notes/build/hash, history, axe",flush=True)
                finally:
                    browser.close()
    finally:
        cleanup_users()


if __name__=="__main__":
    main()
