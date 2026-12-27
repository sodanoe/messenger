"""Manage own sessions on mobile, retain current access, admin revokes without deactivation."""
import os

from playwright.sync_api import expect, sync_playwright

from tests.browser.support import WEB, account, call, cleanup_users, sign_in, user_password, users


def session_id(page):
    return page.evaluate("""() => {
        const body = localStorage.getItem('msng_token').split('.')[1].replace(/-/g,'+').replace(/_/g,'/');
        return JSON.parse(atob(body+'='.repeat((4-body.length%4)%4))).sid;
    }""")


def main():
    admin=call('/auth/login',json={'username':'admin','password':os.environ['ADMIN_PASSWORD']})['access_token']
    alice,original,aid=account(admin)
    errors=[]
    try:
        with sync_playwright() as pw:
            browser=pw.chromium.launch(executable_path=os.getenv('CHROMIUM_PATH'))
            try:
                current=sign_in(browser,alice,errors)
                other=sign_in(browser,alice,errors)
                current_sid=session_id(current)
                other_sid=session_id(other)
                current.set_viewport_size({'width':390,'height':844})
                current.get_by_title('Профиль',exact=True).click()
                current.locator('[data-profile-section="privacy"]').click()
                current.get_by_role('button',name='Активные сеансы',exact=False).click()
                panel=current.get_by_role('region',name='Активные сеансы',exact=True)
                expect(panel.locator(f'[data-session-id="{current_sid}"]').get_by_text('Это устройство',exact=True)).to_be_visible()
                row=panel.locator(f'[data-session-id="{other_sid}"]')
                expect(row).to_be_visible()
                assert current.evaluate('document.documentElement.scrollWidth <= document.documentElement.clientWidth')
                if os.getenv('QA_SESSIONS_SCREENSHOT'):
                    current.screenshot(path=os.environ['QA_SESSIONS_SCREENSHOT'])
                current.once('dialog',lambda dialog:dialog.accept())
                row.get_by_role('button',name='Завершить сеанс',exact=True).click()
                expect(row).to_have_count(0)
                expect(other.get_by_placeholder('admin')).to_be_visible(timeout=16000)
                # A freshly signed-in device appears after refresh and can be
                # revoked together with all remaining sessions without losing ours.
                other.get_by_placeholder('admin').fill(alice)
                other.locator('input[type=password]').fill(user_password)
                other.get_by_text('Войти',exact=True).click()
                expect(other.get_by_title('Профиль',exact=True)).to_be_visible()
                renewed=session_id(other)
                panel.get_by_role('button',name='Обновить список сеансов',exact=True).click()
                expect(panel.locator(f'[data-session-id="{renewed}"]')).to_be_visible()
                current.once('dialog',lambda dialog:dialog.accept())
                panel.get_by_role('button',name='Завершить все остальные сеансы',exact=True).click()
                expect(panel.get_by_text('Других сеансов нет',exact=True)).to_be_visible()
                expect(other.get_by_placeholder('admin')).to_be_visible(timeout=16000)
                assert session_id(current)==current_sid
                # Admin can end all sessions without marking the account inactive.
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
                page.get_by_label('Поиск пользователей',exact=True).fill(alice)
                user=page.locator(f'[data-account-id="{aid}"]')
                expect(user.get_by_text('Активен',exact=True)).to_be_visible()
                page.once('dialog',lambda dialog:dialog.accept())
                user.get_by_role('button',name='Завершить сеансы',exact=True).click()
                expect(current.get_by_placeholder('admin')).to_be_visible(timeout=16000)
                expect(user.get_by_text('Активен',exact=True)).to_be_visible()
                assert not errors,errors
                print('PASS: mobile session list, remote revoke, current preserved, admin revoke without deactivation')
            finally:
                browser.close()
    finally:
        replacement=call('/auth/login',json={'username':alice,'password':user_password})['access_token']
        users[users.index(original)]=replacement
        cleanup_users()


if __name__ == '__main__':
    main()
