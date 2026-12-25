"""Mobile create webhook, one-time secret, delivery to fixed group and revoke."""
import os
from urllib.parse import parse_qs, urlparse
from uuid import uuid4

from playwright.sync_api import Error, expect, sync_playwright

from tests.browser.support import WEB, account, call, cleanup_users, sign_in


def exercise_picker(page, group):
    """Deterministic UI-only pagination and delayed stale request proof."""
    pattern = "**/webhook-chats?*"
    held = []
    first = {"id": group, "name": "Webhook QA group"}
    extra = {"id": group + 10000000, "name": "Synthetic second page"}
    def intercept(route):
        query = parse_qs(urlparse(route.request.url).query)
        mode = query.get("q", [""])[0]
        if mode not in ("page-proof", "stale-proof"):
            route.continue_()
        elif "cursor" not in query:
            route.fulfill(json={"chats":[first], "next_cursor":1})
        elif mode == "page-proof":
            route.fulfill(json={"chats":[first, extra], "next_cursor":None})
        else:
            held.append(route)
    page.route(pattern, intercept)
    search = page.get_by_label("Поиск чата вебхука", exact=True)
    select = page.get_by_label("Чат вебхука", exact=True)
    option = select.locator(f'option[value="{group}"]')
    next_page = page.get_by_role("button", name="Показать ещё", exact=True)
    search.fill("page-proof")
    expect(option).to_have_count(1)
    next_page.click()
    expect(select.locator(f'option[value="{extra["id"]}"]')).to_have_count(1)
    expect(option).to_have_count(1)  # duplicate across pages is deduplicated
    expect(next_page).to_have_count(0)
    search.fill("stale-proof")
    expect(next_page).to_be_visible()
    next_page.click()
    for _ in range(20):
        if held:
            break
        page.wait_for_timeout(50)
    assert held
    search.fill("no matching synthetic group")
    expect(option).to_have_count(0)
    expect(page.get_by_text("Нет доступных групп или каналов", exact=True)).to_be_visible()
    search.fill("Webhook QA group")
    expect(option).to_have_count(1)
    try:
        held[0].fulfill(json={"chats":[extra], "next_cursor":None})
    except Error:
        # Chromium may discard a route once its fetch is cancelled.
        assert held[0].request.failure
    page.wait_for_timeout(200)
    expect(option).to_have_count(1)
    expect(select.locator(f'option[value="{extra["id"]}"]')).to_have_count(0)
    expect(next_page).to_have_count(0)
    page.unroute(pattern, intercept)
    search.fill("")
    expect(option).to_have_count(1)


def main():
    admin=call('/auth/login',json={'username':'admin','password':os.environ['ADMIN_PASSWORD']})['access_token']
    alice,a,_=account(admin)
    username='qa_hook_'+uuid4().hex[:8]
    bot=call('/admin/bots',admin,json={'username':username})
    group=call('/chats/group',a,json={'name':'Webhook QA group','member_ids':[bot['id']]})['id']
    errors=[]
    try:
        with sync_playwright() as pw:
            browser=pw.chromium.launch(executable_path=os.getenv('CHROMIUM_PATH'))
            try:
                root=browser.new_page(viewport={'width':390,'height':844})
                root.set_default_timeout(12000)
                root.on('pageerror',lambda e: errors.append(str(e)))
                root.goto(WEB)
                root.get_by_placeholder('admin').fill('admin')
                root.locator('input[type=password]').fill(os.environ['ADMIN_PASSWORD'])
                root.get_by_text('Войти',exact=True).click()
                root.get_by_title('Профиль',exact=True).click()
                root.get_by_role('button',name='Админ-панель',exact=False).click()
                root.get_by_role('button',name='Боты',exact=True).click()
                root.get_by_label('Поиск ботов',exact=True).fill(username)
                card=root.locator(f'[data-bot-id="{bot["id"]}"]')
                card.get_by_role('button',name='Интеграции',exact=True).click()
                root.get_by_role('button',name='Входящие',exact=True).click()
                root.get_by_label('Название вебхука',exact=True).fill('QA monitoring')
                exercise_picker(root, group)
                root.get_by_label('Чат вебхука',exact=True).select_option(str(group))
                root.get_by_role('button',name='Создать вебхук',exact=True).click()
                secret_box=root.get_by_role('status').filter(has_text='Сохраните токен сейчас')
                expect(secret_box).to_be_visible()
                secret=secret_box.locator('code').inner_text()
                assert secret.startswith('msng_hook_') and len(secret)==53
                root.get_by_role('button',name='Готово',exact=True).click()
                expect(secret_box).to_have_count(0)
                assert secret not in root.locator('body').inner_text() and secret not in root.evaluate('JSON.stringify(localStorage)')
                assert root.evaluate('document.documentElement.scrollWidth <= document.documentElement.clientWidth')
                if os.getenv('QA_HOOK_SCREENSHOT'):
                    root.screenshot(path=os.environ['QA_HOOK_SCREENSHOT'])
                member=sign_in(browser,alice,errors)
                member.get_by_text('Webhook QA group',exact=True).click()
                sent=call('/hooks/incoming',secret,json={'text':'Webhook delivered','event_id':'event-'+uuid4().hex})
                row=member.locator(f'[data-msg-id="{sent["id"]}"]')
                expect(row.get_by_text('Webhook delivered',exact=True)).to_be_visible()
                expect(row.get_by_text('Бот',exact=True)).to_be_visible()
                root.once('dialog',lambda dialog:dialog.accept())
                root.get_by_role('button',name='Отозвать',exact=True).click()
                expect(root.get_by_text('Отозвано',exact=True)).to_be_visible()
                assert not errors,errors
                print('PASS: mobile incoming webhook, pagination dedup and stale request discarded, one-time secret, real delivery and revoke')
            finally:
                browser.close()
    finally:
        call(f"/admin/bots/{bot['id']}/active",admin,'PATCH',json={'active':False})
        call(f'/chats/{group}',a,'DELETE')
        cleanup_users()


if __name__=='__main__':
    main()
