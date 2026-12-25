"""Outgoing integration UI in disabled default and isolated fake-egress QA."""
import os
import time
from uuid import uuid4

from playwright.sync_api import expect, sync_playwright

from tests.browser.support import WEB, account, call, cleanup_users, sign_in


def main():
    admin=call('/auth/login',json={'username':'admin','password':os.environ['ADMIN_PASSWORD']})['access_token']
    alice,a,_=account(admin)
    username='qa_outgoing_'+uuid4().hex[:8]
    bot=call('/admin/bots',admin,json={'username':username})
    group=call('/chats/group',a,json={'name':'Outgoing QA group','member_ids':[bot['id']]})['id']
    path=f"/admin/bots/{bot['id']}/outgoing-webhooks"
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
                root.locator(f'[data-bot-id="{bot["id"]}"]').get_by_role('button',name='Интеграции',exact=True).click()
                root.get_by_role('button',name='Исходящие',exact=True).click()
                if os.getenv('QA_OUTGOING_MOCK')=='1':
                    assert call(path,admin,'GET')['allowed_hosts']==['hooks.example.invalid']
                    root.get_by_label('Название вебхука',exact=True).fill('QA outgoing')
                    root.get_by_label('Чат вебхука',exact=True).select_option(str(group))
                    root.get_by_label('HTTPS-адрес получателя',exact=True).fill('https://hooks.example.invalid/qa')
                    root.get_by_label('Первое слово сообщения',exact=True).fill('!qa')
                    root.once('dialog',lambda dialog:dialog.accept())
                    root.get_by_role('button',name='Создать вебхук',exact=True).click()
                    secret_box=root.get_by_role('status').filter(has_text='Сохраните ключ подписи сейчас')
                    expect(secret_box).to_be_visible()
                    key=secret_box.locator('code').inner_text()
                    assert key.startswith('msng_sign_') and len(key)==53
                    root.get_by_role('button',name='Готово',exact=True).click()
                    assert key not in root.locator('body').inner_text() and key not in root.evaluate('JSON.stringify(localStorage)')
                    member=sign_in(browser,alice,errors)
                    member.get_by_text('Outgoing QA group',exact=True).click()
                    call(f'/chats/{group}/messages',a,json={'content':'!qa browser delivery'})
                    deadline=time.monotonic()+15
                    while time.monotonic()<deadline:
                        data=call(path,admin,'GET')['webhooks'][0]
                        if data['last_result']=='delivered':
                            break
                        root.wait_for_timeout(500)
                    assert data['last_result']=='delivered',data
                    root.get_by_role('button',name='Обновить список',exact=True).click()
                    expect(root.get_by_text('Доставлено',exact=False)).to_be_visible()
                    if os.getenv('QA_OUTGOING_SCREENSHOT'):
                        root.screenshot(path=os.environ['QA_OUTGOING_SCREENSHOT'])
                    root.once('dialog',lambda dialog:dialog.accept())
                    root.get_by_role('button',name='Отозвать',exact=True).click()
                    expect(root.get_by_text('Отозвано',exact=True)).to_be_visible()
                    print('PASS: mobile outgoing signed integration setup, delivery status and revoke (fake egress)')
                else:
                    expect(root.get_by_text('Исходящие вебхуки выключены',exact=True)).to_be_visible()
                    expect(root.get_by_role('button',name='Создать вебхук',exact=True)).to_have_count(0)
                    print('PASS: mobile outgoing integrations disabled by default; no create or network')
                assert root.evaluate('document.documentElement.scrollWidth <= document.documentElement.clientWidth')
                assert not errors,errors
            finally:
                browser.close()
    finally:
        call(f"/admin/bots/{bot['id']}/active",admin,'PATCH',json={'active':False})
        call(f'/chats/{group}',a,'DELETE')
        cleanup_users()


if __name__=='__main__':
    main()
