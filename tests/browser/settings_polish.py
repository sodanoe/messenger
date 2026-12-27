"""Actual Settings layout, native time fields and explicit daily-DND draft contract."""
from datetime import datetime
import os
from pathlib import Path
from zoneinfo import ZoneInfo

import httpx
from playwright.sync_api import expect, sync_playwright

from tests.browser.appearance_accents import ACCENTS, verify_colors
from tests.browser.profile_navigation import audit
from tests.browser.support import WEB, account, call, cleanup_users, user_password
from tests.local.guard import require_local_qa

PATH = "/users/me/dnd"
ZONE = "Europe/Amsterdam"
NIGHT = {"start_minute": 1320, "end_minute": 480, "timezone": ZONE}
REMOTE = {"start_minute": 1260, "end_minute": 420, "timezone": "Europe/Berlin"}


def shot(page, profile, name):
    if directory := os.getenv("MESSENGER_QA_RESULTS"):
        page.screenshot(path=str(Path(directory)/f"settings-{profile}-{name}.png"), scale="css")


def geometry(sidebar):
    result=sidebar.evaluate("""el=>{
      const buttons=[...el.querySelectorAll('[class*=accentOption]')];
      const rect=e=>e.getBoundingClientRect();
      const names=buttons.map(b=>b.lastElementChild);
      const positions=buttons.map(rect);
      const rows=[...new Set(positions.map(r=>Math.round(r.y)))];
      const fields=[...el.querySelectorAll('[class*=settingField] input,[class*=settingField] select')];
      const fieldBounds=fields.map(f=>{const r=rect(f),p=rect(f.closest('[class*=settingField]'));return {
        id:f.id,width:r.width,parent:p.width,height:r.height,within:r.x>=p.x-1&&r.right<=p.right+1
      }});
      return {rows:rows.map(y=>positions.filter(r=>Math.round(r.y)===y).length),
        noClip:names.every(n=>{
          // Firefox's ink overflow can extend beyond the line-height even
          // when all actual text is visible inside the button. Measure each
          // rendered text line against the card; reject hidden ellipses.
          const style=getComputedStyle(n),card=rect(n.parentElement),range=document.createRange();
          range.selectNodeContents(n);
          return style.overflowX==='visible'&&style.overflowY==='visible'&&style.textOverflow!=='ellipsis'&&
            [...range.getClientRects()].every(r=>r.x>=card.x-1&&r.right<=card.right+1&&r.y>=card.y-1&&r.bottom<=card.bottom+1);
        }),
        fieldBounds,allInside:document.documentElement.scrollWidth<=document.documentElement.clientWidth};
    }""")
    assert result["rows"]==[4,4],result
    assert result["noClip"] and result["allInside"],result
    assert all(f["within"] and abs(f["width"]-f["parent"])<2 and f["height"]>=44 for f in result["fieldBounds"]),result
    return result


def open_settings(page,language="ru"):
    expect(page.locator('[data-profile-menu]')).to_be_visible()
    page.locator('[data-profile-menu]').click()
    label="Настройки" if language=="ru" else "Settings"
    page.get_by_text(label,exact=True).click()
    sidebar=page.locator('aside[data-profile-screen="settings"]')
    expect(sidebar).to_be_visible()
    return sidebar


def check_appearance(page,sidebar,profile,all_accents):
    group=sidebar.get_by_role("group",name="Цветовой акцент")
    expect(group.get_by_role("button")).to_have_count(8)
    shot(page,profile,"ru-default")
    for mode,name in (("dark","Тёмная"),("light","Светлая")):
        sidebar.get_by_role("button",name=name,exact=True).click()
        expect(page.locator("html")).to_have_attribute("data-theme",mode)
        for key,label in (ACCENTS if all_accents else (ACCENTS[0],ACCENTS[-1])):
            btn=group.get_by_role("button",name=label,exact=True)
            btn.focus()
            btn.press("Enter")
            expect(btn).to_have_attribute("aria-pressed","true")
            expect(group.locator('[aria-pressed="true"]')).to_have_count(1)
            expect(page.locator("html")).to_have_attribute("data-accent",key)
            assert verify_colors(page)
            assert btn.evaluate("el=>el.querySelector('[aria-hidden=true]').textContent")== "✓"
            assert btn.evaluate("el=>getComputedStyle(el.querySelector('[aria-hidden=true]')).outlineStyle")=="solid"
            geometry(sidebar)
            audit(page,sidebar)
        group.scroll_into_view_if_needed()
        shot(page,profile,"ru-"+mode+"-accents")


def saved(token):
    return call(PATH,token,"GET")


def save_response(page,button,status):
    with page.expect_response(lambda r:r.request.method=="PATCH" and r.url.endswith(PATH+"/schedule")) as event:
        button.click()
    assert event.value.status==status,event.value.status
    return event.value


def assert_status(section,schedule):
    now=datetime.now(ZoneInfo(schedule["timezone"]))
    minute=now.hour*60+now.minute
    start,end=schedule["start_minute"],schedule["end_minute"]
    active=(start<=minute<end) if start<end else (minute>=start or minute<end)
    expect(section.locator('[data-schedule-saved]')).to_contain_text("Тихие часы сейчас активны" if active else "Расписание включено")


def run_profile(browser, user,token,profile,params,all_accents):
    page=browser.new_page(**params)
    page.set_default_timeout(12000)
    errors=[]
    writes=[]
    page.on("pageerror",lambda e: errors.append(str(e)))
    page.on("request",lambda r:writes.append(r.post_data_json) if r.method=="PATCH" and r.url.endswith(PATH+"/schedule") else None)
    try:
        page.goto(WEB)
        page.get_by_placeholder("admin").fill(user)
        page.locator('input[type=password]').fill(user_password)
        page.get_by_role("button",name="Войти",exact=True).click()
        sidebar=open_settings(page)
        axe=Path(os.environ["QA_VISUAL_AXE"])
        assert axe.is_file(),"Pinned axe required for dedicated settings gate"
        page.add_script_tag(path=str(axe))
        check_appearance(page,sidebar,profile,all_accents)
        section=sidebar.get_by_role("region",name="Тихие часы каждый день",exact=True)
        switch=section.get_by_role("switch",name="Тихие часы каждый день",exact=True)
        start=section.get_by_label("Начало тихих часов",exact=True)
        end=section.get_by_label("Конец тихих часов",exact=True)
        zone=section.get_by_label("Часовой пояс",exact=True)
        save=section.get_by_role("button",name="Сохранить расписание",exact=True)
        discard=section.get_by_role("button",name="Отменить изменения",exact=True)
        disable=section.get_by_role("button",name="Отключить расписание",exact=True)
        expect(switch).to_have_attribute("aria-checked","false")
        expect(start).to_have_count(0)
        expect(section.locator('[data-schedule-saved]')).to_have_text("Расписание выключено")
        switch.scroll_into_view_if_needed()
        shot(page,profile,"ru-off")
        switch.focus()
        switch.press("Space")
        expect(switch).to_have_attribute("aria-checked","true")
        expect(switch).to_be_focused()
        page.keyboard.press("Tab")
        expect(start).to_be_focused()
        start.fill("22:00")
        end.fill("08:00")
        zone.fill(ZONE)
        assert not writes and saved(token)["dnd_schedule"] is None
        geometry(sidebar)
        assert section.locator('[class*=timeReadback]').all_text_contents()==["22:00","08:00"]
        expect(start).to_have_attribute("type","time")
        expect(start).to_have_attribute("lang","ru-RU")
        end.scroll_into_view_if_needed()
        audit(page,sidebar)
        shot(page,profile,"ru-native-times")
        zone.scroll_into_view_if_needed()
        shot(page,profile,"ru-enabled-draft")
        # Hide without writing; re-open retains typed values.
        switch.click()
        expect(start).to_have_count(0)
        expect(section.locator('[data-schedule-draft]')).to_contain_text("Черновик остаётся в форме")
        assert not writes and saved(token)["dnd_schedule"] is None
        switch.click()
        expect(start).to_have_value("22:00")
        expect(end).to_have_value("08:00")
        expect(zone).to_have_value(ZONE)
        discard.click()
        expect(switch).to_have_attribute("aria-checked","false")
        expect(start).to_have_count(0)
        assert not writes and saved(token)["dnd_schedule"] is None

        # Temporary operation is independent and survives both writes.
        sidebar.get_by_label("Включить «Не беспокоить» на",exact=True).select_option("30")
        expect(sidebar.get_by_text("Не беспокоить до",exact=False)).to_be_visible()
        timed=saved(token)["dnd_until"]
        assert timed
        switch.click()
        start.fill("22:00")
        end.fill("22:00")
        expect(save).to_be_disabled()
        expect(section.get_by_text("Начало и конец должны различаться",exact=True)).to_be_visible()
        end.fill("08:00")
        zone.fill("Unknown/Zone")
        save_response(page,save,422)
        expect(section.get_by_role("alert")).to_have_text("Проверьте время и часовой пояс. Расписание не сохранено.")
        expect(zone).to_have_value("Unknown/Zone")
        expect(switch).to_have_attribute("aria-checked","true")
        assert saved(token)["dnd_schedule"] is None
        zone.fill(ZONE)
        save_response(page,save,200)
        expect(section.get_by_role("alert")).to_have_count(0)
        expect(save).to_be_disabled()
        assert writes==[{"schedule":{**NIGHT,"timezone":"Unknown/Zone"}},{"schedule":NIGHT}],writes
        assert saved(token)["dnd_schedule"]==NIGHT and saved(token)["dnd_until"]==timed
        assert_status(section,NIGHT)

        # Remote write via the real second API worker. Unsaved fields remain
        # independent; the saved status updates, cancel restores remote values.
        start.fill("23:00")
        with httpx.Client(base_url=os.environ["SECOND_BASE_URL"],timeout=10) as other:
            response=other.patch(PATH+"/schedule",headers={"Authorization":"Bearer "+token},json={"schedule":REMOTE})
            response.raise_for_status()
            assert response.json()["dnd_schedule"]==REMOTE
        expect(section.locator('[data-schedule-draft]')).to_contain_text("Расписание изменено на другом устройстве")
        expect(start).to_have_value("23:00")
        expect(zone).to_have_value(ZONE)
        assert saved(token)["dnd_schedule"]==REMOTE
        discard.click()
        expect(start).to_have_value("21:00")
        expect(end).to_have_value("07:00")
        expect(zone).to_have_value("Europe/Berlin")
        expect(save).to_be_disabled()

        # Toggle off while enabled: saved state stays active. Cancel restores.
        switch.click()
        expect(start).to_have_count(0)
        expect(section.locator('[data-schedule-draft]')).to_contain_text("Расписание останется включённым")
        expect(disable).to_be_enabled()
        assert len(writes)==2 and saved(token)["dnd_schedule"]==REMOTE
        discard.click()
        expect(switch).to_have_attribute("aria-checked","true")
        expect(start).to_have_value("21:00")
        switch.click()
        assert len(writes)==2 and saved(token)["dnd_schedule"]==REMOTE
        # Reload never applies an unsaved draft and shows authoritative saved data.
        page.reload()
        sidebar=open_settings(page)
        section=sidebar.get_by_role("region",name="Тихие часы каждый день",exact=True)
        switch=section.get_by_role("switch",name="Тихие часы каждый день",exact=True)
        expect(switch).to_have_attribute("aria-checked","true")
        expect(section.get_by_label("Часовой пояс",exact=True)).to_have_value("Europe/Berlin")
        switch.click()
        disable=section.get_by_role("button",name="Отключить расписание",exact=True)
        save_response(page,disable,200)
        expect(section.locator('[data-schedule-saved]')).to_have_text("Расписание выключено")
        expect(switch).to_have_attribute("aria-checked","false")
        assert saved(token)["dnd_schedule"] is None and saved(token)["dnd_until"]==timed
        assert writes[-1]=={"schedule":None} and len(writes)==3
        sidebar.get_by_label("Язык",exact=True).select_option("en")
        section=sidebar.get_by_role("region",name="Daily quiet hours",exact=True)
        section.get_by_role("switch",name="Daily quiet hours",exact=True).click()
        expect(section.get_by_label("Quiet hours start",exact=True)).to_have_value("22:00")
        expect(section.get_by_label("Quiet hours start",exact=True)).to_have_attribute("lang","en")
        expect(section.locator('[class*=timeReadback]')).to_have_count(0)
        section.get_by_label("Time zone",exact=True).fill("America/Argentina/ComodRivadavia")
        geometry(sidebar)
        page.add_script_tag(path=str(axe)) # reload replaced the original script
        audit(page,sidebar)
        section.get_by_label("Time zone",exact=True).scroll_into_view_if_needed()
        shot(page,profile,"en-long-zone")
        sidebar.get_by_role("button",name="Dark",exact=True).click()
        expect(page.locator("html")).to_have_attribute("data-theme","dark")
        audit(page,sidebar)
        shot(page,profile,"en-dark")
        assert not errors,errors
    except Exception:
        shot(page,profile,"failure")
        raise
    finally:
        page.close()


def main():
    require_local_qa(os.environ)
    admin=call("/auth/login",json={"username":"admin","password":os.environ["ADMIN_PASSWORD"]})["access_token"]
    try:
        with sync_playwright() as pw:
            profiles=[("chromium",1366,768,None)]
            if os.getenv("QA_SETTINGS_MATRIX")=="1":
                profiles.extend([("chromium",360,780,"Pixel 7"),("chromium",320,640,"Pixel 7"),
                  ("firefox",1366,768,None),("webkit",1366,768,None),("webkit",390,844,"iPhone 13")])
            for engine,width,height,device in profiles:
                user,token,_=account(admin)
                browser=getattr(pw,engine).launch(**({"executable_path":os.environ["CHROMIUM_PATH"]} if engine=="chromium" and os.getenv("CHROMIUM_PATH") else {}))
                profile=f"{engine}-{width}"
                try:
                    run_profile(browser,user,token,profile,{**(pw.devices[device] if device else {}),
                        "viewport":{"width":width,"height":height},"locale":"ru-RU"},width==320)
                    print(f"PASS {profile}: 4-column accents, keyboard/axe, RU/EN native time; actual 422/200, draft hide/cancel/reload, cross-worker DST-zone schedule, temporary DND independent",flush=True)
                finally:
                    browser.close()
    finally:
        cleanup_users()


if __name__=="__main__":
    main()
