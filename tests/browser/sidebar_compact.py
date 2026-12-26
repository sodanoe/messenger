"""Compact sidebar: real data, selection, disclosure, badges and narrow touch UI."""

import json
import os
from pathlib import Path
from playwright.sync_api import expect, sync_playwright
from tests.browser.support import (
    api,
    call,
    cleanup_users,
    sign_in,
    user_password,
    users,
)


def named(admin, name):
    invite = call("/auth/invite", admin)["code"]
    token = call(
        "/auth/register",
        json={"username": name, "password": user_password, "invite_code": invite},
    )["access_token"]
    users.append(token)
    return token, call("/users/me", token, "GET")["id"]


def measure(page):
    return page.locator("aside").evaluate("""aside=>{
      const a=aside.getBoundingClientRect();const rows=[...aside.querySelectorAll('[data-chat-row]')];
      const first=rows[0]; const scroller=first?.closest('section')?.parentElement;
      const s=scroller?.getBoundingClientRect()??a;
      return {viewport:[innerWidth,innerHeight],sidebarWidth:Math.round(a.width),total:rows.length,
        visible:rows.filter(r=>{const b=r.getBoundingClientRect();return b.top>=Math.max(s.top,a.top)&&b.bottom<=Math.min(s.bottom,a.bottom,innerHeight)}).length,
        listTop:Math.round(s.top),listHeight:Math.round(s.height),rowHeight:first?Math.round(first.getBoundingClientRect().height):0,
        controlsBeforeList:Math.round(s.top-a.top),overflow:document.documentElement.scrollWidth>document.documentElement.clientWidth};
    }""")


def main():
    directory = os.getenv("UI_BASELINE_DIR")
    output = Path(directory) if directory else None
    if output:
        output.mkdir(parents=True, exist_ok=True)
    admin = call(
        "/auth/login",
        json={"username": "admin", "password": os.environ["ADMIN_PASSWORD"]},
    )["access_token"]
    owner, oid = named(admin, "demo_marta")
    peer, pid = named(admin, "demo_anton")
    chats = []
    try:
        channels = [
            "Общий",
            "Разработка",
            "Объявления",
            "Поддержка",
            "Выпуски",
            "Инфраструктура",
            "Документы",
            "Идеи",
        ]
        groups = [
            "Дизайн",
            "Релиз 1.0",
            "QA лаборатория",
            "Продукт",
            "Мобильное приложение",
            "Команда",
            "Планирование",
            "Обратная связь",
            "Интеграции",
            "Очень длинное название рабочего диалога для тестирования обрезания текста",
        ]
        for i, name in enumerate(channels):
            c = call(
                "/channels/",
                owner,
                json={
                    "name": name,
                    "slug": f"demo-channel-{i}",
                    "visibility": "public",
                },
            )["id"]
            chats.append(c)
            if i in (0, 1, 2):
                call(f"/channels/{c}/join", peer)
                call(
                    f"/chats/{c}/messages", peer, json={"content": "Обновление проекта"}
                )
            else:
                call(
                    f"/chats/{c}/messages", owner, json={"content": "Добро пожаловать"}
                )
        for i, name in enumerate(groups):
            c = call("/chats/group", owner, json={"name": name, "member_ids": [pid]})[
                "id"
            ]
            chats.append(c)
            call(
                f"/chats/{c}/messages",
                peer if i % 3 == 0 else owner,
                json={"content": "Проверяем следующий этап."},
            )
        for name in (
            "demo_anna",
            "demo_ivan",
            "demo_sasha",
            "demo_olga",
            "demo_maxim",
            "demo_nina",
        ):
            token, uid = named(admin, name)
            call("/contacts", owner, json={"username": name})
            c = call("/chats/direct", owner, json={"user_id": uid})["id"]
            chats.append(c)
            call(f"/chats/{c}/messages", owner, json={"content": "Привет!"})
        for c in (chats[0], chats[8], chats[-1]):
            call(f"/chats/{c}/favorite", owner, "PATCH", json={"favorite": True})
        # Real mention and a real three-digit thread count, both on disposable data.
        call(
            f"/chats/{chats[1]}/messages",
            peer,
            json={"content": "@demo_marta проверьте сборку"},
        )
        root = call(
            f"/chats/{chats[9]}/messages",
            owner,
            json={"content": "Thread badge fixture"},
        )["id"]
        call(
            f"/chats/{chats[9]}/threads/{root}/follow",
            owner,
            "PATCH",
            json={"following": True},
        )
        for i in range(101):
            call(
                f"/chats/{chats[9]}/messages",
                peer,
                json={"content": f"Reply {i}", "thread_root_id": root},
            )

        errors = []
        results = {}
        with sync_playwright() as pw:
            browser = pw.chromium.launch(executable_path=os.getenv("CHROMIUM_PATH"))
            try:
                for name, width, height in [
                    ("desktop", 1366, 768),
                    ("mobile", 390, 844),
                ]:
                    page = sign_in(browser, "demo_marta", errors)
                    page.set_viewport_size({"width": width, "height": height})
                    page.evaluate("localStorage.setItem('theme','dark')")
                    page.reload()
                    expect(page.locator("html")).to_have_attribute("data-theme", "dark")
                    expect(page.locator("aside [data-chat-row]")).to_have_count(
                        len(chats)
                    )
                    expect(
                        page.locator('[data-quick-nav="threads"] [data-nav-count]')
                    ).to_have_text("101")
                    expect(
                        page.locator('[data-quick-nav="mentions"] [data-nav-count]')
                    ).to_have_text("1")
                    expect(
                        page.locator(
                            f'[data-chat-row="{chats[1]}"] [data-chat-mentions]'
                        )
                    ).to_have_text("1")
                    # No duplicate top-level navigation, filter initially off.
                    filter_button = page.get_by_role(
                        "button", name="Фильтр чатов", exact=True
                    )
                    expect(filter_button).not_to_have_attribute(
                        "data-filter-active", "true"
                    )
                    filter_button.click()
                    menu = page.get_by_role("dialog", name="Фильтр чатов")
                    menu.get_by_role("button", name="Непрочитанные", exact=True).click()
                    expect(filter_button).to_have_attribute(
                        "data-filter-active", "true"
                    )
                    filter_button.click()
                    menu.get_by_role("button", name="Все чаты", exact=True).click()
                    expect(filter_button).not_to_have_attribute(
                        "data-filter-active", "true"
                    )
                    catalog = page.get_by_role(
                        "button", name="Каталог каналов", exact=True
                    )
                    catalog.click()
                    expect(
                        page.get_by_role("region", name="Каналы", exact=True)
                    ).to_be_visible()
                    page.get_by_label("Назад к чатам").click()
                    page.get_by_role("button", name="Создать", exact=True).click()
                    create = page.get_by_role("dialog", name="Создать", exact=True)
                    for entry in [
                        "Новый диалог",
                        "Создать закрытую группу",
                        "Создать канал",
                        "Каталог каналов",
                    ]:
                        expect(
                            create.get_by_role("button", name=entry, exact=True)
                        ).to_be_visible()
                    page.keyboard.press("Escape")
                    page.get_by_role("button", name="Мои треды", exact=True).click()
                    expect(
                        page.locator('[data-quick-nav="threads"]')
                    ).to_have_attribute("aria-current", "page")
                    expect(page.get_by_role("region", name="Мои треды")).to_be_visible()
                    page.get_by_role("button", name="Упоминания", exact=True).click()
                    expect(
                        page.locator('[data-quick-nav="mentions"]')
                    ).to_have_attribute("aria-current", "page")
                    expect(
                        page.get_by_role("region", name="Упоминания")
                    ).to_be_visible()
                    page.get_by_role("button", name="Сохранённые", exact=True).click()
                    expect(page.locator('[data-quick-nav="saved"]')).to_have_attribute(
                        "aria-current", "page"
                    )
                    page.get_by_label("Назад к чатам").click()
                    channels = page.locator('[data-sidebar-section="channels"]')
                    disclosure = channels.locator("button[aria-expanded]").first
                    disclosure.focus()
                    disclosure.press("Enter")
                    expect(disclosure).to_have_attribute("aria-expanded", "false")
                    expect(channels.locator("[data-section-unread]")).to_be_visible()
                    assert channels.locator("[data-chat-row]").count() == 0
                    page.reload()
                    expect(
                        channels.locator("button[aria-expanded]").first
                    ).to_have_attribute("aria-expanded", "false")
                    channels.locator("button[aria-expanded]").first.press("Space")
                    expect(
                        channels.locator("button[aria-expanded]").first
                    ).to_have_attribute("aria-expanded", "true")
                    expect(channels.locator("[data-section-unread]")).to_have_count(0)
                    if name == "desktop":
                        page.locator("aside").get_by_text("Дизайн", exact=True).click()
                        expect(page.locator("[data-message-scroll]")).to_be_visible()
                    expect(page.locator('[data-quick-nav="threads"] [data-nav-count]')).to_have_text('101')
                    expect(page.locator('[data-quick-nav="mentions"] [data-nav-count]')).to_have_text('1')
                    page.wait_for_timeout(100)
                    results[name] = measure(page)
                    min_rows = 15 if name == "desktop" else 11
                    assert results[name]["visible"] >= min_rows, results[name]
                    if output:
                        page.screenshot(path=str(output / f"after-{name}.png"))
                    if name == "mobile":
                        page.locator("aside").get_by_text("Дизайн", exact=True).click()
                        expect(page.locator("[data-message-scroll]")).to_be_visible()
                        if output:
                            page.screenshot(path=str(output / "after-mobile-chat.png"))
                        page.get_by_role("button", name="‹", exact=True).click()
                        for narrow in (320, 360):
                            page.set_viewport_size({"width": narrow, "height": 844})
                            bar = page.locator("[data-quick-navigation]")
                            assert bar.evaluate(
                                "el=>el.scrollWidth<=el.clientWidth+1"
                            ), narrow
                            assert page.evaluate(
                                "document.documentElement.scrollWidth<=document.documentElement.clientWidth"
                            ), narrow
                            heights = bar.locator("button").evaluate_all(
                                "els=>els.map(e=>e.getBoundingClientRect().top)"
                            )
                            assert max(heights) - min(heights) < 2, heights
                            expect(
                                bar.locator('[data-nav-count="101"]')
                            ).to_be_visible()
                        page.set_viewport_size({"width": 390, "height": 844})
                        row = page.locator(f'[data-chat-row="{chats[0]}"]')
                        touch = page.context.new_cdp_session(page)
                        touch.send(
                            "Emulation.setTouchEmulationEnabled",
                            {"enabled": True, "maxTouchPoints": 1},
                        )
                        page.wait_for_timeout(150)
                        row.scroll_into_view_if_needed()
                        button = row.locator("button").first
                        box = button.bounding_box()
                        x, y = box["x"] + box["width"] / 2, box["y"] + box["height"] / 2
                        page.evaluate("""() => {
                          window.__touchQA=[];
                          for (const type of ['pointerdown','pointerup','pointercancel','pointerleave','contextmenu','click','touchstart','touchend']) {
                            document.addEventListener(type,e=>window.__touchQA.push({type:e.type,pointer:e.pointerType,primary:e.isPrimary,target:e.target?.closest?.('[data-chat-row]')?.dataset.chatRow}),true);
                          }
                        }""")
                        assert page.evaluate('([x,y])=>document.elementFromPoint(x,y)?.closest("[data-chat-row]")?.dataset.chatRow',[x,y])==str(chats[0])
                        touch.send(
                            "Input.dispatchTouchEvent",
                            {"type": "touchStart", "touchPoints": [{"x": x, "y": y}]},
                        )
                        page.wait_for_timeout(650)
                        action = page.get_by_role(
                            "dialog", name="Действия чата: Общий", exact=True
                        )
                        try:
                            expect(action).to_be_visible()
                        except AssertionError:
                            print('TOUCH EVENTS',page.evaluate('window.__touchQA'),flush=True)
                            raise
                        touch.send(
                            "Input.dispatchTouchEvent",
                            {"type": "touchEnd", "touchPoints": []},
                        )
                        expect(page.locator("aside")).to_be_visible()
                        expect(action).to_be_visible()
                        action.get_by_role("button", name="Закрыть меню").click()
                        expect(action).to_have_count(0)
                        touch.detach()
                    page.close()
                assert not errors, errors
            finally:
                browser.close()
        if output:
            (output / "metrics.json").write_text(
                json.dumps(results, ensure_ascii=False, indent=2)
            )
        print("BASELINE", json.dumps(results, ensure_ascii=False))
        print(
            "PASS: compact sidebar desktop/mobile row counts, badges, long press, disclosure persistence, filter/catalog and narrow viewport"
        )
    finally:
        for c in chats:
            # Direct chats are only hidden per-user; cleanup whole synthetic users below.
            api.delete(f"/chats/{c}", headers={"Authorization": "Bearer " + owner})
        cleanup_users()


if __name__ == "__main__":
    main()
