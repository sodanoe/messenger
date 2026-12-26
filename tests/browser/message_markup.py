"""Real storage and rendering of safe formatting in timeline and threads."""
import os

from playwright.sync_api import expect, sync_playwright

from tests.browser.support import account, api, call, cleanup_users, photo, sign_in


def verify_message(row, peer, emoji):
    expect(row.locator(f'strong [data-mention="{peer}"]')).to_have_count(1)
    expect(row.locator(f'[data-mention="{peer}"]')).to_have_count(1)
    expect(row.get_by_role('img',name=f':{emoji}:')).to_have_count(1)
    expect(row.locator('em')).to_have_text('важно')
    expect(row.locator('del')).to_have_text('позже')
    expect(row.get_by_role('listitem')).to_have_count(4)
    expect(row.locator('ol')).to_have_attribute('start','3')
    expect(row.locator('ul code')).to_have_text(f'@{peer} :{emoji}: **План** https://example.test')
    expect(row.locator('pre code')).to_have_text('const title = "План";')
    expect(row.get_by_role('link')).to_have_count(3)
    link=row.get_by_role('link',name='План',exact=True)
    expect(link).to_have_attribute('href','https://example.test/docs')
    expect(link).to_have_attribute('rel','noopener noreferrer')
    expect(row.get_by_role('link',name='Письмо')).to_have_attribute('href','mailto:qa@example.test')
    expect(row.locator(f'script, [onerror], img:not([alt=":{emoji}:"])')).to_have_count(0)
    assert row.evaluate("el => el.scrollWidth <= el.clientWidth + 1")


def main():
    admin=call('/auth/login',json={'username':'admin','password':os.environ['ADMIN_PASSWORD']})['access_token']
    alice,a,_=account(admin)
    bob,b,bid=account(admin)
    emoji='markup_qa_wave'
    group=call('/chats/group',a,json={'name':'Markup QA','member_ids':[bid]})['id']
    path=f'/chats/{group}'
    sticker=call('/emojis/',a,data={'shortcode':emoji},files={'file':('markup.png',photo.getvalue(),'image/png')})
    text='\n'.join([
        f'**План @{bob} :{emoji}:** _важно_ ~~позже~~', 'Строка 2', '',
        f'- `@{bob} :{emoji}: **План** https://example.test`', '- [План](https://example.test/docs)',
        '3. [Письмо](mailto:qa@example.test)', '4. `'+'x'*160+'`',
        '```js','const title = "План";','```',
        '<img src="https://other.test/x" onerror="window.injected=1">',
        '![pixel](https://other.test/p.png) [x](javascript:alert(1)) [y](data:text/html,test)',
        f'[label @{bob}](https://example.test/no-ping)',
    ])
    try:
        quote=call(path+'/messages',b,json={'content':'**Цитата**'})['id']
        msg=call(path+'/messages',a,json={'content':text,'reply_to_id':quote})
        assert msg['content']==text and [m['username'] for m in msg['mentions']]==[bob]
        root=msg['id']
        reply=call(path+'/messages',a,json={'content':text,'thread_root_id':root})['id']
        ignored=call(path+'/messages',a,json={'content':f'[@{bob}](https://example.test) <a title="@{bob}"> `@{bob}`'})
        assert not ignored.get('mentions',[])
        errors=[]
        with sync_playwright() as pw:
            browser=pw.chromium.launch(executable_path=os.getenv('CHROMIUM_PATH'))
            try:
                for mobile in (False,True):
                    page=sign_in(browser,alice,errors)
                    external=[]
                    def block(route):
                        external.append(route.request.url)
                        route.abort()
                    page.route('https://*.test/**',block)
                    if mobile:
                        page.set_viewport_size({'width':390,'height':844})
                    page.locator('aside').get_by_text('Markup QA',exact=True).click()
                    row=page.locator(f'[data-msg-id="{root}"]')
                    row.wait_for()
                    expect(row.get_by_text('Цитата',exact=True)).to_have_count(1)
                    verify_message(row,bob,emoji)
                    if not mobile:
                        page.get_by_title('Поиск по сообщениям',exact=True).click()
                        page.get_by_placeholder('Поиск по сообщениям...').fill('план')
                        expect(row.locator('pre mark[data-selected="true"]')).to_have_count(1)
                        expect(row.locator('mark[data-selected="true"]')).to_have_count(4)
                        page.get_by_placeholder('Поиск по сообщениям...').fill('docs')
                        expect(row.get_by_role('link',name='План',exact=True).locator('mark[data-selected="true"]')).to_have_count(1)
                        page.keyboard.press('Escape')
                    row.locator('[data-has-replies="true"]').click()
                    thread=page.locator(f'[data-thread-message-id="{reply}"]')
                    thread.wait_for()
                    verify_message(thread,bob,emoji)
                    if mobile:
                        assert page.evaluate('document.documentElement.scrollWidth <= document.documentElement.clientWidth')
                    assert not external,external
                    assert page.evaluate('window.injected === undefined')
                    page.close()
                page=sign_in(browser,alice,errors)
                page.locator('aside').get_by_text('Markup QA',exact=True).click()
                value='**UI send** _raw_ [link](https://example.test)'
                editor=page.locator('.chat-area textarea')
                editor.fill(value)
                editor.press('Enter')
                expect(page.locator('[data-msg-id]').filter(has_text='UI send').locator('strong')).to_have_text('UI send')
                history=call(path+'/messages?scope=timeline&mark_read=false',a,'GET')['messages']
                assert any(m['content']==value for m in history)
                page.close()
                assert not errors,errors
                print('PASS: real markdown storage, desktop/mobile timeline and thread, search, mentions, custom emoji, and safe links')
            finally:
                browser.close()
    finally:
        api.delete(f'/emojis/{sticker["id"]}',headers={'Authorization':'Bearer '+a})
        call(path,a,'DELETE')
        cleanup_users()


if __name__=='__main__':
    main()
