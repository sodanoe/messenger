"""Real administrator invitation UI, mobile controls and non-admin isolation."""
import os

from playwright.sync_api import expect, sync_playwright

from tests.browser.support import WEB, account, call, cleanup_users, sign_in


def main():
    admin=call('/auth/login',json={'username':'admin','password':os.environ['ADMIN_PASSWORD']})['access_token']
    alice,_,_=account(admin)
    errors=[]
    created=[]
    try:
        with sync_playwright() as pw:
            browser=pw.chromium.launch(executable_path=os.getenv('CHROMIUM_PATH'))
            try:
                page=browser.new_page(viewport={'width':390,'height':844})
                page.set_default_timeout(12000)
                page.on('pageerror',lambda e: errors.append(str(e)))
                page.goto(WEB)
                page.get_by_placeholder('admin').fill('admin')
                page.locator('input[type=password]').fill(os.environ['ADMIN_PASSWORD'])
                page.get_by_text('Войти',exact=True).click()
                page.get_by_title('Профиль',exact=True).click()
                page.get_by_role('button',name='Админ-панель',exact=False).click()
                panel=page.get_by_role('region',name='Управление приглашениями',exact=True)
                expect(panel).to_be_visible()
                panel.get_by_label('Срок действия',exact=False).select_option('24')
                with page.expect_response('**/admin/invites') as response:
                    panel.get_by_role('button',name='Создать инвайт',exact=True).click()
                invite=response.value.json()
                created.append(invite['id'])
                row=panel.locator(f'[data-invite-id="{invite["id"]}"]')
                expect(row.get_by_text(invite['code'],exact=True)).to_be_visible()
                expect(row.get_by_text('Активно',exact=True)).to_be_visible()
                assert page.evaluate('document.documentElement.scrollWidth <= document.documentElement.clientWidth')
                # Record only the synthetic QA screen, never a production code.
                if os.getenv('QA_ADMIN_SCREENSHOT'):
                    page.screenshot(path=os.environ['QA_ADMIN_SCREENSHOT'])
                page.evaluate("Object.defineProperty(navigator,'clipboard',{value:{writeText:async value=>{window.qaCopied=value;}},configurable:true})")
                row.get_by_role('button',name='Скопировать код',exact=True).click()
                assert page.evaluate('qaCopied')==invite['code']
                page.once('dialog',lambda dialog:dialog.accept())
                row.get_by_role('button',name='Отозвать',exact=True).click()
                expect(row).to_have_count(0)
                panel.get_by_label('Состояние приглашений',exact=True).select_option('revoked')
                expect(row.get_by_text('Отозвано',exact=True)).to_be_visible()
                expect(row.get_by_text(invite['code'],exact=True)).to_have_count(0)
                expect(row.get_by_role('button',name='Скопировать код',exact=True)).to_have_count(0)
                page.once('dialog',lambda dialog:dialog.accept())
                row.get_by_role('button',name='Удалить приглашение',exact=True).click()
                expect(row).to_have_count(0)
                created.remove(invite['id'])
                active=call('/admin/invites',admin,json={})
                removed=call('/admin/invites',admin,json={})
                created.extend([active['id'],removed['id']])
                call(f"/admin/invites/{removed['id']}/revoke",admin,'PATCH')
                panel.get_by_role('button',name='Обновить список',exact=True).click()
                revoked_row=panel.locator(f'[data-invite-id="{removed["id"]}"]')
                expect(revoked_row).to_be_visible()
                cleanup=panel.get_by_role('button',name='Очистить завершённые',exact=True)
                page.once('dialog',lambda dialog:dialog.dismiss())
                cleanup.click()
                expect(revoked_row).to_be_visible()
                page.once('dialog',lambda dialog:dialog.accept())
                cleanup.click()
                expect(revoked_row).to_have_count(0)
                created.remove(removed['id'])
                panel.get_by_label('Состояние приглашений',exact=True).select_option('active')
                active_row=panel.locator(f'[data-invite-id="{active["id"]}"]')
                expect(active_row.get_by_text(active['code'],exact=True)).to_be_visible()
                expect(active_row.get_by_role('button',name='Удалить приглашение',exact=True)).to_have_count(0)
                expect(cleanup).to_have_count(0)
                second=sign_in(browser,alice,errors)
                second.get_by_title('Профиль',exact=True).click()
                expect(second.get_by_text('Админ-панель',exact=True)).to_have_count(0)
                assert not errors,errors
                print('PASS: mobile admin invite create/expiry/copy/revoke/filter, inactive code redacted, individual/bulk cleanup confirmed, active and non-admin safe')
            finally:
                browser.close()
    finally:
        for invite_id in created:
            call(f'/admin/invites/{invite_id}/revoke',admin,'PATCH')
        cleanup_users()


if __name__ == '__main__':
    main()
