"""Mobile bot creation, one-time secret and real scoped delivery."""
import os
from uuid import uuid4

from playwright.sync_api import expect, sync_playwright

from tests.browser.support import WEB, account, call, cleanup_users, sign_in


def main():
    admin=call('/auth/login',json={'username':'admin','password':os.environ['ADMIN_PASSWORD']})['access_token']
    alice,a,_=account(admin)
    username='qa_bot_'+uuid4().hex[:8]
    bot_id=None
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
                root.get_by_label('Имя бота',exact=True).fill(username)
                root.get_by_role('button',name='Создать бота',exact=True).click()
                expect(root.get_by_role('heading',name=username)).to_be_visible()
                bot_id=call('/admin/bots?q='+username,admin,'GET')['bots'][0]['id']
                root.get_by_label('Название токена',exact=True).fill('QA mobile')
                root.get_by_label('Список чатов',exact=True).check()
                root.get_by_role('button',name='Создать токен',exact=True).click()
                secret_box=root.get_by_role('status').filter(has_text='Сохраните токен сейчас')
                expect(secret_box).to_be_visible()
                key=secret_box.locator('code').inner_text()
                assert key.startswith('msng_bot_') and len(key)==52
                assert root.evaluate('document.documentElement.scrollWidth <= document.documentElement.clientWidth')
                root.get_by_role('button',name='Готово',exact=True).click()
                expect(secret_box).to_have_count(0)
                assert key not in root.locator('body').inner_text()
                assert key not in root.evaluate('JSON.stringify(localStorage)')
                if os.getenv('QA_BOT_SCREENSHOT'):
                    root.screenshot(path=os.environ['QA_BOT_SCREENSHOT'])
                member=sign_in(browser,alice,errors)
                group=call('/chats/group',a,json={'name':'Bot QA display','member_ids':[bot_id]})['id']
                expect(member.get_by_text('Bot QA display',exact=True)).to_be_visible()
                member.get_by_text('Bot QA display',exact=True).click()
                sent=call(f'/bot/chats/{group}/messages',key,json={'content':'Scoped machine hello','client_id':str(uuid4())})
                row=member.locator(f'[data-msg-id="{sent["id"]}"]')
                expect(row.get_by_text('Scoped machine hello',exact=True)).to_be_visible()
                expect(row.get_by_text('Бот',exact=True)).to_be_visible()
                member.reload()
                member.get_by_text('Bot QA display',exact=True).click()
                expect(row.get_by_text('Бот',exact=True)).to_be_visible()
                root.once('dialog',lambda dialog:dialog.accept())
                root.get_by_role('button',name='Отозвать',exact=True).click()
                expect(root.get_by_text('Отозвано',exact=True)).to_be_visible()
                root.once('dialog',lambda dialog:dialog.accept())
                root.get_by_role('button',name='Деактивировать',exact=True).click()
                expect(root.get_by_text('Деактивирован',exact=True)).to_be_visible()
                assert not errors,errors
                print('PASS: mobile bot creation, scoped token displayed once, live/history bot badge, revoke and deactivate')
                call(f'/chats/{group}',a,'DELETE')
            finally:
                browser.close()
    finally:
        if bot_id:
            call(f'/admin/bots/{bot_id}/active',admin,'PATCH',json={'active':False})
        cleanup_users()


if __name__=='__main__':
    main()
