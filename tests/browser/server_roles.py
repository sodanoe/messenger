"""Grant and demote a delegated administrator with live menu updates."""
import os

from playwright.sync_api import expect, sync_playwright

from tests.browser.support import WEB, account, call, cleanup_users, sign_in


def main():
    admin=call('/auth/login',json={'username':'admin','password':os.environ['ADMIN_PASSWORD']})['access_token']
    alice,a,aid=account(admin)
    errors=[]
    try:
        with sync_playwright() as pw:
            browser=pw.chromium.launch(executable_path=os.getenv('CHROMIUM_PATH'))
            try:
                member=sign_in(browser,alice,errors)
                member.get_by_title('Профиль',exact=True).click()
                expect(member.get_by_text('Админ-панель',exact=True)).to_have_count(0)
                root=browser.new_page(viewport={'width':390,'height':844})
                root.set_default_timeout(12000)
                root.on('pageerror',lambda e: errors.append(str(e)))
                root.goto(WEB)
                root.get_by_placeholder('admin').fill('admin')
                root.locator('input[type=password]').fill(os.environ['ADMIN_PASSWORD'])
                root.get_by_text('Войти',exact=True).click()
                root.get_by_title('Профиль',exact=True).click()
                root.get_by_role('button',name='Админ-панель',exact=False).click()
                root.get_by_role('button',name='Пользователи',exact=True).click()
                root.get_by_label('Поиск пользователей',exact=True).fill(alice)
                row=root.locator(f'[data-account-id="{aid}"]')
                expect(row.get_by_text(alice,exact=True)).to_be_visible()
                expect(root.locator('[data-account-id]')).to_have_count(1)
                assert root.evaluate('document.documentElement.scrollWidth <= document.documentElement.clientWidth')
                if os.getenv('QA_ROLES_SCREENSHOT'):
                    root.screenshot(path=os.environ['QA_ROLES_SCREENSHOT'])
                root.once('dialog',lambda dialog:dialog.accept())
                row.get_by_role('button',name='Назначить администратором',exact=True).click()
                expect(row.get_by_text('Администратор сервера',exact=True)).to_be_visible()
                expect(member.get_by_text('Админ-панель',exact=True)).to_be_visible()
                member.get_by_role('button',name='Админ-панель',exact=False).click()
                expect(member.get_by_role('region',name='Управление приглашениями')).to_be_visible()
                expect(member.get_by_role('button',name='Журнал',exact=True)).to_have_count(0)
                member.get_by_role('button',name='Пользователи',exact=True).click()
                expect(member.get_by_role('region',name='Управление пользователями')).to_be_visible()
                expect(member.get_by_role('button',name='Назначить администратором',exact=True)).to_have_count(0)
                expect(member.get_by_role('button',name='Восстановить пароль',exact=True)).to_have_count(0)
                assert call('/users/me',a,'GET')['is_admin'] is True
                root.once('dialog',lambda dialog:dialog.accept())
                row.get_by_role('button',name='Снять роль администратора',exact=True).click()
                expect(row.get_by_role('button',name='Назначить администратором',exact=True)).to_be_visible()
                expect(member.get_by_role('region',name='Управление пользователями')).to_have_count(0)
                expect(member.get_by_text('Админ-панель',exact=True)).to_have_count(0)
                expect(member.get_by_title('Профиль',exact=True)).to_be_visible()
                expect(member.get_by_text('Выйти из аккаунта',exact=True)).to_be_visible()
                assert call('/users/me',a,'GET')['is_admin'] is False
                assert not errors,errors
                print('PASS: mobile primary grants/demotes administrator, actor UI live update, delegation cannot promote, session retained')
            finally:
                browser.close()
    finally:
        call(f'/admin/users/{aid}/role',admin,'PATCH',json={'role':'member'})
        cleanup_users()


if __name__ == '__main__':
    main()
