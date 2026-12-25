"""Admin deactivation logs out the account and preserves the peer's draft/history."""
import os

from playwright.sync_api import expect, sync_playwright

from tests.browser.support import WEB, account, api, call, cleanup_users, sign_in, user_password, users


def main():
    admin=call('/auth/login',json={'username':'admin','password':os.environ['ADMIN_PASSWORD']})['access_token']
    alice,a,aid=account(admin)
    bob,b,bid=account(admin)
    call('/contacts',a,json={'username':bob})
    cid=call('/chats/direct',a,json={'user_id':bid})['id']
    path=f'/chats/{cid}'
    mid=call(path+'/messages',a,json={'content':'Existing conversation survives'})['id']
    errors=[]
    try:
        with sync_playwright() as pw:
            browser=pw.chromium.launch(executable_path=os.getenv('CHROMIUM_PATH'))
            try:
                disabled=sign_in(browser,alice,errors)
                peer=sign_in(browser,bob,errors)
                peer.locator('aside').get_by_text(alice,exact=True).click()
                expect(peer.locator(f'[data-msg-id="{mid}"]')).to_be_visible()
                editor=peer.locator('.chat-area textarea').first
                editor.fill('Keep this draft even when disabled')
                page=browser.new_page(viewport={'width':390,'height':844})
                page.set_default_timeout(12000)
                page.on('pageerror',lambda e: errors.append(str(e)))
                page.goto(WEB)
                page.get_by_placeholder('admin').fill('admin')
                page.locator('input[type=password]').fill(os.environ['ADMIN_PASSWORD'])
                page.get_by_text('Войти',exact=True).click()
                page.get_by_title('Профиль',exact=True).click()
                page.get_by_role('button',name='Админ-панель',exact=False).click()
                page.get_by_role('button',name='Пользователи',exact=True).click()
                panel=page.get_by_role('region',name='Управление пользователями',exact=True)
                panel.get_by_label('Поиск пользователей',exact=True).fill(alice)
                row=panel.locator(f'[data-account-id="{aid}"]')
                expect(row.get_by_text(alice,exact=True)).to_be_visible()
                expect(panel.locator('[data-account-id]')).to_have_count(1)
                page.set_viewport_size({'width':320,'height':750})
                assert page.evaluate('document.documentElement.scrollWidth <= document.documentElement.clientWidth')
                page.set_viewport_size({'width':390,'height':844})
                if os.getenv('QA_ADMIN_USERS_SCREENSHOT'):
                    page.screenshot(path=os.environ['QA_ADMIN_USERS_SCREENSHOT'])
                page.once('dialog',lambda dialog:dialog.accept())
                row.get_by_role('button',name='Деактивировать',exact=True).click()
                expect(row.get_by_text('Деактивирован',exact=True)).to_be_visible()
                expect(peer.get_by_text('Аккаунт деактивирован. Отправка недоступна.',exact=True)).to_be_visible()
                expect(peer.locator(f'[data-msg-id="{mid}"]')).to_be_visible()
                expect(editor).to_have_count(0)
                expect(disabled.get_by_placeholder('admin')).to_be_visible(timeout=16000)
                # Restore without creating a new account or conversation.
                panel.get_by_label('Состояние аккаунтов',exact=True).select_option('inactive')
                expect(row).to_be_visible()
                row.get_by_role('button',name='Активировать',exact=True).click()
                expect(row).to_have_count(0)
                expect(editor).to_have_value('Keep this draft even when disabled')
                disabled.get_by_placeholder('admin').fill(alice)
                disabled.locator('input[type=password]').fill(user_password)
                disabled.get_by_text('Войти',exact=True).click()
                expect(disabled.get_by_title('Профиль',exact=True)).to_be_visible()
                disabled.locator('aside').get_by_text(bob,exact=True).click()
                expect(disabled.locator(f'[data-msg-id="{mid}"]')).to_be_visible()
                editor.press('Enter')
                expect(disabled.locator('[data-msg-id]').filter(has_text='Keep this draft even when disabled')).to_be_visible()
                assert not errors,errors
                print('PASS: mobile admin deactivate/reactivate, current session revoked, peer draft and history retained')
            finally:
                browser.close()
    finally:
        call(f'/admin/users/{aid}/active',admin,'PATCH',json={'active':True})
        login=call('/auth/login',json={'username':alice,'password':user_password})
        users[users.index(a)]=login['access_token']
        api.delete(path,headers={'Authorization':'Bearer '+b})
        cleanup_users()


if __name__ == '__main__':
    main()
