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


def mobile_geometry(page, group_id, long_id, width):
    """Actual mobile DOM geometry, including the widest supported badge strings."""
    page.set_viewport_size({"width": width, "height": 844})
    stats = page.locator("aside").evaluate("""(aside, ids) => {
        const rect = el => el.getBoundingClientRect();
        const style = el => getComputedStyle(el);
        const size = el => Math.round(rect(el).height);
        const fits = el => el.scrollWidth <= el.clientWidth + 1;
        const list = aside.querySelector('[data-sidebar-list]');
        const sections = [...list.querySelectorAll('[data-sidebar-section]')];
        const header = aside.firstElementChild;
        const title = header.firstElementChild;
        const nav = aside.querySelector('[data-quick-navigation]');
        const buttons = [...nav.querySelectorAll('button')];
        const labels = buttons.slice(0, 2).map(b => b.querySelector('span:not([aria-hidden])'));
        const badges = [...nav.querySelectorAll('[data-nav-count]')];
        const row = list.querySelector('[data-chat-row="'+ids.group+'"]');
        const long = list.querySelector('[data-chat-row="'+ids.long+'"]');
        const item = row.firstElementChild;
        const avatar = item.firstElementChild.firstElementChild;
        const getName = row => row.firstElementChild.lastElementChild.firstElementChild.firstElementChild;
        const longName = getName(long);
        const originals = badges.map(b => b.textContent);
        let stress;
        try {
            // The real thread and mention components have real badge nodes.
            // Stress their documented maximum text synchronously for layout only;
            // this is not a claim about backend unread counts.
            badges.forEach(b => b.textContent = '999+');
            stress = {
                nav: fits(nav),
                buttons: buttons.every(fits),
                labels: labels.every(l => rect(l).width > 0 && fits(l)),
                badges: badges.length === 2 && badges.every(fits),
                contained: buttons.every(b => rect(b).left >= rect(nav).left - 1
                    && rect(b).right <= rect(nav).right + 1)
            };
        } finally {
            badges.forEach((b, i) => b.textContent = originals[i]);
        }
        const headers = sections.map(s => s.firstElementChild);
        const rowHeights = [...list.querySelectorAll('[data-chat-row] > button:first-child')].map(size);
        return {
            width: innerWidth,
            docFits: document.documentElement.scrollWidth <= document.documentElement.clientWidth,
            listFits: fits(list), navFits: fits(nav), headerFits: fits(header),
            titleFits: fits(title), titleFont: parseFloat(style(title).fontSize),
            headerTargets: [...header.querySelectorAll('button')].map(b => [rect(b).width, rect(b).height]),
            navFont: parseFloat(style(buttons[0]).fontSize),
            navTargets: buttons.map(b => [rect(b).width, rect(b).height]),
            navTops: buttons.map(b => rect(b).top),
            labels: labels.map(l => ({width: rect(l).width, fits: fits(l)})),
            stress,
            rowHeights, rowFont: parseFloat(style(getName(row)).fontSize),
            avatar: [rect(avatar).width, rect(avatar).height],
            sectionFont: parseFloat(style(headers[0].querySelector('h3')).fontSize),
            sectionHeights: headers.map(size),
            listInset: rect(sections[0]).top - rect(list).top,
            sectionGaps: sections.slice(1).map((sect, i) => rect(sect).top - rect(sections[i]).bottom),
            headerRowGaps: sections.filter(s => s.querySelector('[data-chat-row]')).map(s =>
                rect(s.querySelector('[data-chat-row]')).top - rect(s.firstElementChild).bottom),
            longClipped: longName.scrollWidth > longName.clientWidth,
            ellipsis: style(longName).textOverflow === 'ellipsis' && style(longName).whiteSpace === 'nowrap',
        };
    }""", {"group": group_id, "long": long_id})
    assert stats["width"] == width, stats
    assert all(stats[k] for k in ("docFits", "listFits", "navFits", "headerFits", "titleFits")), stats
    assert stats["titleFont"] >= 18 and stats["navFont"] >= 14 and stats["rowFont"] >= 16, stats
    assert stats["sectionFont"] >= 13 and min(stats["sectionHeights"]) >= 36, stats
    assert all(w >= 44 and h >= 44 for w, h in stats["headerTargets"] + stats["navTargets"]), stats
    assert min(stats["rowHeights"]) >= 44 and max(stats["rowHeights"]) <= 46, stats
    assert min(stats["avatar"]) >= 32, stats
    assert max(stats["navTops"]) - min(stats["navTops"]) < 2, stats
    assert all(label["width"] > 0 and label["fits"] for label in stats["labels"]), stats
    assert all(stats["stress"].values()), stats
    assert stats["listInset"] <= 4 and max(stats["sectionGaps"], default=0) <= 2, stats
    assert max(stats["headerRowGaps"], default=0) <= 2, stats
    assert stats["longClipped"] and stats["ellipsis"], stats
    return stats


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
                    page.get_by_role("region", name="Каналы", exact=True).get_by_role(
                        "button", name="Назад к чатам", exact=True
                    ).click()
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
                    page.get_by_role("region", name="Сохранённые сообщения", exact=True).get_by_role(
                        "button", name="Назад к чатам", exact=True
                    ).click()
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
                        selected = page.locator(f'[data-chat-row="{chats[8]}"]')
                        selected.locator("button").first.click()
                        expect(page.locator("[data-message-scroll]")).to_be_visible()
                        expect(selected).to_have_attribute("data-selected", "true")
                        assert selected.evaluate("el=>getComputedStyle(el).backgroundColor !== 'rgba(0, 0, 0, 0)'")
                        selected.hover()
                        action = selected.locator("button").last
                        expect(action).to_have_css("opacity", "1")
                        selected.locator("button").first.focus()
                        page.keyboard.press("Tab")
                        expect(action).to_be_focused()
                        assert action.evaluate("el=>el.matches(':focus-visible') && parseFloat(getComputedStyle(el).outlineWidth)>=2")
                    expect(page.locator('[data-quick-nav="threads"] [data-nav-count]')).to_have_text('101')
                    expect(page.locator('[data-quick-nav="mentions"] [data-nav-count]')).to_have_text('1')
                    page.wait_for_timeout(100)
                    results[name] = measure(page)
                    min_rows = 15 if name == "desktop" else 11
                    assert results[name]["visible"] >= min_rows, results[name]
                    if name == "desktop":
                        assert results[name]["rowHeight"] == 32, results[name]
                    if output:
                        page.screenshot(path=str(output / f"after-{name}.png"))
                    if name == "mobile":
                        page.locator("aside").get_by_text("Дизайн", exact=True).click()
                        expect(page.locator("[data-message-scroll]")).to_be_visible()
                        if output:
                            page.screenshot(path=str(output / "after-mobile-chat.png"))
                        page.locator(".chat-area").get_by_role("button", name="Назад к чатам", exact=True).click()
                        results["mobileGeometry"] = {}
                        for narrow in (320, 360, 390):
                            results["mobileGeometry"][str(narrow)] = mobile_geometry(
                                page, chats[8], chats[17], narrow
                            )
                            if output:
                                page.screenshot(path=str(output / f"after-mobile-{narrow}.png"))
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
            "PASS: compact sidebar desktop/mobile row counts, larger mobile typography/avatar, 44px targets, 320/360/390px labels & widest badges, minimal section gaps, long-name ellipsis, long press, focus/selection, disclosure/filter/catalog"
        )
    finally:
        for c in chats:
            # Direct chats are only hidden per-user; cleanup whole synthetic users below.
            api.delete(f"/chats/{c}", headers={"Authorization": "Bearer " + owner})
        cleanup_users()


if __name__ == "__main__":
    main()
