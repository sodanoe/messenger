"""Actual 429 preserves an unsent message for a successful retry."""
import os
import re

from playwright.sync_api import expect, sync_playwright

from tests.browser.support import account, call, cleanup_users, sign_in
from tests.support.isolated_browser_redis import exhaust_message_write_counter, reset_message_write_counter


def main():
    admin=call('/auth/login',json={'username':'admin','password':os.environ['ADMIN_PASSWORD']})['access_token']
    alice,a,aid=account(admin)
    _,_,bid=account(admin)
    group=call('/chats/group',a,json={'name':'Rate limit QA','member_ids':[bid]})['id']
    errors=[]
    try:
        with sync_playwright() as pw:
            browser=pw.chromium.launch(executable_path=os.getenv('CHROMIUM_PATH'))
            try:
                page=sign_in(browser,alice,errors)
                page.get_by_text('Rate limit QA',exact=True).click()
                editor=page.locator('textarea')
                editor.wait_for()
                exhaust_message_write_counter(aid)
                editor.fill('Rate-limited draft')
                with page.expect_response(lambda response: response.request.method=='POST' and response.url.endswith(f'/chats/{group}/messages')) as response:
                    editor.press('Enter')
                assert response.value.status==429
                expect(page.get_by_text(re.compile('Слишком много действий с сообщениями'))).to_be_visible()
                restore=page.get_by_role('button',name='Вернуть в поле',exact=True)
                expect(restore).to_be_visible()
                assert call(f'/chats/{group}/messages?mark_read=false',a,'GET')['messages']==[]
                reset_message_write_counter(aid)
                restore.click()
                expect(editor).to_have_value('Rate-limited draft')
                editor.press('Enter')
                expect(page.locator('[data-msg-id]').get_by_text('Rate-limited draft',exact=True)).to_be_visible()
                assert len(call(f'/chats/{group}/messages?mark_read=false',a,'GET')['messages'])==1
                assert not errors,errors
                print('PASS: actual message 429, localized retry guidance, unsent text restored and delivered once')
            finally:
                browser.close()
    finally:
        reset_message_write_counter(aid)
        call(f'/chats/{group}',a,'DELETE')
        cleanup_users()


if __name__=='__main__':
    main()
