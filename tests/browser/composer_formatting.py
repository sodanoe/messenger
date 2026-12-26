"""Exercise the shared formatting controls against real stored messages."""
import os
from playwright.sync_api import expect, sync_playwright
from tests.browser.support import account, call, cleanup_users, sign_in


def select_all(editor, text):
    editor.fill(text)
    editor.evaluate('el => el.setSelectionRange(0,el.value.length)')


def show_toolbar(scope):
    toolbar = scope.get_by_role('group', name='Панель форматирования')
    if not toolbar.is_visible():
        scope.get_by_role('button', name='Форматирование текста', exact=True).click()
    expect(toolbar).to_be_visible()
    return toolbar


def main():
    admin = call('/auth/login', json={'username':'admin','password':os.environ['ADMIN_PASSWORD']})['access_token']
    alice, a, _ = account(admin)
    _, b, bid = account(admin)
    cid = call('/chats/group', a, json={'name':'Format toolbar QA','member_ids':[bid]})['id']
    path = f'/chats/{cid}'
    root = call(path+'/messages', b, json={'content':'Formatting root'})['id']
    errors = []
    try:
        with sync_playwright() as pw:
            browser = pw.chromium.launch(executable_path=os.getenv('CHROMIUM_PATH'))
            try:
                for mobile in (False, True):
                    page = sign_in(browser, alice, errors)
                    if mobile:
                        page.set_viewport_size({'width':390,'height':844})
                    page.locator('aside').get_by_text('Format toolbar QA',exact=True).click()
                    area = page.locator('.chat-area')
                    editor = area.get_by_placeholder('Сообщение…')
                    toolbar = show_toolbar(area)
                    suffix = 'mobile' if mobile else 'desktop'
                    text = 'Bold '+suffix
                    select_all(editor,text)
                    toolbar.get_by_role('button',name='Жирный текст',exact=True).click()
                    expect(editor).to_have_value('**'+text+'**')
                    assert editor.evaluate('el => el.value.slice(el.selectionStart,el.selectionEnd)') == text
                    # Toolbar buttons do not send or modify unrelated drafts.
                    assert not any(m['content']=='**'+text+'**' for m in call(path+'/messages?scope=timeline&mark_read=false',a,'GET')['messages'])
                    if not mobile:
                        editor.press('Control+b')
                        expect(editor).to_have_value(text)
                        editor.press('Control+b')
                        expect(editor).to_have_value('**'+text+'**')
                    area.get_by_role('button',name='Отправить',exact=True).click()
                    expect(page.locator('[data-msg-id]').filter(has_text=text).locator('strong').filter(has_text=text)).to_have_text(text)
                    assert any(m['content']=='**'+text+'**' for m in call(path+'/messages?scope=timeline&mark_read=false',a,'GET')['messages'])
                    # The link button selects its URL placeholder; users can type
                    # the address without losing the label or introducing HTML.
                    select_all(editor,'Docs '+suffix)
                    toolbar.get_by_role('button',name='Ссылка',exact=True).click()
                    expect(editor).to_have_value('[Docs '+suffix+'](https://)')
                    assert editor.evaluate('el => el.value.slice(el.selectionStart,el.selectionEnd)') == 'https://'
                    editor.press('Backspace')
                    editor.type('https://example.test/docs')
                    area.get_by_role('button',name='Отправить',exact=True).click()
                    expect(page.get_by_role('link',name='Docs '+suffix,exact=True)).to_have_attribute('href','https://example.test/docs')
                    # Shared tool in the independently persisted thread editor.
                    page.locator(f'[data-msg-id="{root}"]').hover()
                    page.locator(f'[data-msg-id="{root}"]').get_by_title('Ответить в треде').click()
                    panel = page.locator('section[aria-label="Треды"]')
                    thread = panel.get_by_label('Ответ в треде')
                    tools = show_toolbar(panel)
                    snippet = 'const '+suffix+' = 1;'
                    select_all(thread,snippet)
                    tools.get_by_role('button',name='Блок кода',exact=True).click()
                    expect(thread).to_have_value('```\n'+snippet+'\n```')
                    assert thread.evaluate('el => el.value.slice(el.selectionStart,el.selectionEnd)') == snippet
                    panel.get_by_role('button',name='Отправить',exact=True).click()
                    expect(panel.locator('pre code').filter(has_text=snippet)).to_have_text(snippet)
                    if mobile:
                        assert page.evaluate('document.documentElement.scrollWidth <= document.documentElement.clientWidth')
                    page.close()
                assert not errors,errors
                print('PASS: formatting toolbar, selection, keyboard shortcuts, safe link editing and rendered thread code on desktop/mobile')
            finally:
                browser.close()
    finally:
        call(path,a,'DELETE')
        cleanup_users()


if __name__ == '__main__':
    main()
