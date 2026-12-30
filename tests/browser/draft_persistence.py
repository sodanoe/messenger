"""Text drafts survive reload, do not persist pending attachments or cross accounts."""
import os

from playwright.sync_api import expect, sync_playwright

from tests.browser.support import account, api, call, cleanup_users, photo, sign_in, user_password


def main():
    admin = call('/auth/login', json={'username':'admin','password':os.environ['ADMIN_PASSWORD']})['access_token']
    alice, a, aid = account(admin)
    bob, _, bid = account(admin)
    ids = [call('/chats/group',a,json={'name':name,'member_ids':[bid]})['id'] for name in ('Draft QA One','Draft QA Two')]
    path = f'/chats/{ids[0]}'
    roots = [call(path+'/messages', a, json={'content':text})['id'] for text in ('Draft root one','Draft root two')]
    errors = []
    try:
        with sync_playwright() as pw:
            browser = pw.chromium.launch(executable_path=os.getenv('CHROMIUM_PATH'))
            try:
                page = sign_in(browser,alice,errors)
                editor = page.locator('.chat-area textarea').first
                panel = page.get_by_role('region',name='Треды',exact=True)
                def open_chat(index):
                    page.locator('aside').get_by_text(('Draft QA One','Draft QA Two')[index],exact=True).click()
                    expect(editor).to_be_visible()
                def open_thread(root):
                    page.locator(f'[data-msg-id="{root}"]').hover()
                    page.locator(f'[data-msg-id="{root}"]').get_by_title('Ответить в треде').click()
                    expect(panel.get_by_label('Ответ в треде')).to_be_visible()
                def close_thread():
                    panel.get_by_label('Закрыть треды').click()
                def reload():
                    page.reload()
                    expect(page.get_by_title('Профиль',exact=True)).to_be_visible()
                def stored():
                    return page.evaluate(r"""() => {
                        const entries = Object.entries(localStorage).filter(([key]) => key.startsWith('msng_draft_v1:'));
                        const marker = localStorage.getItem('msng_draft_owner_v1');
                        if (entries.some(([key]) => !key.startsWith('msng_draft_v1:'+marker+':'))) throw new Error('Stale draft generation');
                        return Object.fromEntries(entries.map(([key,value]) => [key.replace(/^(msng_draft_v1:\d+:)[a-z0-9-]+:/,'$1'),value]));
                    }""")

                open_chat(0)
                editor.fill('Timeline draft one')
                open_thread(roots[0])
                panel.get_by_label('Ответ в треде').fill('Thread one draft')
                close_thread()
                open_thread(roots[1])
                panel.get_by_label('Ответ в треде').fill('Thread two draft')
                close_thread()
                open_chat(1)
                editor.fill('Timeline draft two')
                page.locator('.chat-area input[type=file]').set_input_files({'name':'draft.png','mimeType':'image/png','buffer':photo.getvalue()})
                expect(page.locator('img[alt="draft.png"]')).to_be_visible()
                reload()
                row = page.locator('aside button[data-draft="true"]').filter(has_text='Draft QA One')
                expect(row).to_be_visible()
                open_chat(0)
                expect(editor).to_have_value('Timeline draft one')
                open_thread(roots[0])
                expect(panel.get_by_label('Ответ в треде')).to_have_value('Thread one draft')
                panel.get_by_role('button',name='Отправить',exact=True).click()
                expect(panel.get_by_text('Thread one draft',exact=True)).to_be_visible()
                expect(panel.get_by_label('Ответ в треде')).to_have_value('')
                close_thread()
                open_thread(roots[1])
                expect(panel.get_by_label('Ответ в треде')).to_have_value('Thread two draft')
                close_thread()
                open_chat(1)
                expect(editor).to_have_value('Timeline draft two')
                expect(page.locator('img[alt="draft.png"]')).to_have_count(0)
                editor.press('Enter')
                expect(page.locator('[data-msg-id]').filter(has_text='Timeline draft two')).to_be_visible()
                reload()
                open_chat(1)
                expect(editor).to_have_value('')
                open_chat(0)
                open_thread(roots[0])
                expect(panel.get_by_label('Ответ в треде')).to_have_value('')
                close_thread()
                assert stored() == {f'msng_draft_v1:{aid}:chat:{ids[0]}':'Timeline draft one',f'msng_draft_v1:{aid}:thread:{ids[0]}:{roots[1]}':'Thread two draft'}

                # The virtual direct draft is restored without creating a chat.
                def open_direct():
                    page.get_by_title('Поиск',exact=True).click()
                    page.get_by_placeholder('Поиск сотрудников...').fill(bob)
                    page.locator('aside').get_by_text(bob,exact=True).first.click()
                    page.get_by_role('button',name='Написать',exact=True).click()
                    expect(page.get_by_text('Первое сообщение создаст диалог',exact=True)).to_be_visible()
                page.set_viewport_size({'width':390,'height':844})
                page.locator('.chat-area').get_by_role('button',name='Назад к чатам',exact=True).click()
                open_direct()
                editor.fill('First DM draft')
                reload() # no artificial wait: pagehide must flush the last keystroke
                open_direct()
                expect(editor).to_have_value('First DM draft')
                assert not any(c.get('other_user_id') == bid for c in call('/chats/',a,'GET')['chats'])
                page.get_by_role('button',name='Отправить',exact=True).click()
                expect(page.locator('[data-msg-id]').filter(has_text='First DM draft')).to_be_visible()
                assert f'msng_draft_v1:{aid}:chat:{-bid}' not in stored()

                # Explicit logout removes only this account's private draft data.
                page.locator('.chat-area').get_by_role('button',name='Назад к чатам',exact=True).click()
                page.get_by_title('Профиль',exact=True).click()
                page.get_by_role('button',name='Выйти из аккаунта',exact=True).click()
                expect(page.get_by_placeholder('admin')).to_be_visible()
                assert not stored()
                page.get_by_placeholder('admin').fill(bob)
                page.locator('input[type=password]').fill(user_password)
                page.get_by_text('Войти',exact=True).click()
                expect(page.get_by_title('Профиль',exact=True)).to_be_visible()
                open_chat(0)
                expect(editor).to_have_value('')
                assert not stored()
                assert not errors,errors
                print('PASS: timeline and thread drafts, immediate reload, attachments excluded, first DM, mobile and logout/account isolation')
            finally:
                browser.close()
    finally:
        for cid in ids:
            api.delete(f'/chats/{cid}',headers={'Authorization':'Bearer '+a})
        cleanup_users()


if __name__ == '__main__':
    main()
