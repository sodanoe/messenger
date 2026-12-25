"""Mention autocomplete and inbox navigation through real browser UI."""

import os
import re

from playwright.sync_api import expect, sync_playwright

from tests.browser.support import sign_in
from tests.browser.support import account, api, call, users


def select_member(page, editor, username):
    editor.fill('@' + username[:6])
    option = page.get_by_role('option',name=re.compile(re.escape(username)))
    expect(option).to_be_visible()
    option.click()
    expect(editor).to_have_value('@' + username + ' ')


def exercise(browser, alice, bob, a, b, bid):
    errors = []
    group = call('/chats/group',a,json={'name':'Mention UI','member_ids':[bid]})['id']
    path = f'/chats/{group}'
    try:
        first = sign_in(browser,alice,errors)
        second = sign_in(browser,bob,errors)
        first.locator('aside').get_by_text('Mention UI',exact=True).click()
        editor = first.locator('.chat-area textarea')
        select_member(first,editor,bob)
        editor.fill('@'+bob+' old mention')
        editor.press('Enter')
        expect(first.locator('[data-message-scroll]').get_by_text('old mention',exact=False)).to_be_visible()
        old = next(m for m in call(path+'/messages?mark_read=false',a,'GET')['messages'] if 'old mention' in m['content'])
        for i in range(60):
            call(path+'/messages', a, json={'content':f'After mention {i}'})
        second.get_by_role('button',name='Упоминания',exact=True).click()
        inbox = second.locator('section[aria-label="Упоминания"]')
        inbox.get_by_role('button').filter(has_text='old mention').click()
        hit = second.locator(f'[data-msg-id="{old["id"]}"]')
        expect(hit).to_be_visible(timeout=15000)
        expect(hit.locator(f'[data-mention="{bob}"]')).to_be_visible()
        # New mention inside a thread opens that thread and locates the reply.
        root = call(path+'/messages',a,json={'content':'Mention thread root'})['id']
        first.locator(f'[data-msg-id="{root}"]').wait_for()
        first.locator(f'[data-msg-id="{root}"]').get_by_title('Ответить в треде').click()
        panel_a = first.locator('section[aria-label="Треды"]')
        thread_input = panel_a.get_by_label('Ответ в треде')
        select_member(first,thread_input,bob)
        thread_input.fill('@'+bob+' in thread')
        panel_a.get_by_role('button',name='Отправить',exact=True).click()
        expect(panel_a.get_by_text('in thread',exact=False)).to_be_visible()
        second.get_by_role('button',name='Упоминания',exact=True).click()
        inbox.get_by_role('button').filter(has_text='in thread').click()
        panel_b = second.locator('section[aria-label="Треды"]')
        expect(panel_b.get_by_text('in thread',exact=False)).to_be_visible()
        expect(panel_b.locator(f'[data-mention="{bob}"]')).to_be_visible()
        assert not errors, errors
        print('PASS: mention autocomplete in chat/thread, highlight, old history jump and thread inbox navigation')
        first.close()
        second.close()
    finally:
        call(path,a,'DELETE')


def main():
    admin=call('/auth/login',json={'username':'admin','password':os.environ['ADMIN_PASSWORD']})['access_token']
    alice,a,_=account(admin)
    bob,b,bid=account(admin)
    try:
        with sync_playwright() as pw:
            browser=pw.chromium.launch(executable_path=os.getenv('CHROMIUM_PATH'))
            try:
                exercise(browser,alice,bob,a,b,bid)
            finally:
                browser.close()
    finally:
        for token in users:
            api.delete('/users/me',headers={'Authorization':'Bearer '+token})
        api.close()


if __name__ == '__main__':
    main()
