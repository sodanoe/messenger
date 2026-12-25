"""Full history search through the real UI, including thread and older results."""
import os

from playwright.sync_api import expect, sync_playwright

from tests.browser_interface import sign_in
from tests.browser_smoke import account, api, call, users


def exercise(browser, alice, a, bid):
    errors = []
    group = call('/chats/group',a,json={'name':'Search UI','member_ids':[bid]})['id']
    path = f'/chats/{group}'
    try:
        old = call(path+'/messages', a, json={'content':'Uncommon ancient marker'})['id']
        for i in range(60):
            call(path+'/messages', a, json={'content':f'Ordinary history {i}'})
        root = call(path+'/messages', a, json={'content':'Search thread root'})['id']
        call(path+'/messages', a, json={'content':'Uncommon thread marker','thread_root_id':root})
        page = sign_in(browser, alice, errors)
        page.get_by_title('Поиск',exact=True).click()
        page.get_by_role('button',name='Сообщения',exact=True).click()
        page.get_by_placeholder('Поиск по сообщениям...').fill('Uncommon')
        results = page.locator('section[aria-label="Результаты поиска сообщений"]')
        expect(results.get_by_text('Uncommon ancient marker')).to_be_visible()
        expect(results.get_by_text('Uncommon thread marker')).to_be_visible()
        results.get_by_text('Uncommon ancient marker').click()
        expect(page.locator(f'[data-msg-id="{old}"]')).to_be_visible(timeout=15000)
        page.get_by_title('Поиск по сообщениям',exact=True).click()
        page.get_by_placeholder('Поиск по сообщениям...').fill('Uncommon')
        page.get_by_role('button',name='Вся история',exact=True).click()
        results.get_by_text('Uncommon thread marker').click()
        expect(page.locator('section[aria-label="Треды"]').get_by_text('Uncommon thread marker')).to_be_visible()
        assert not errors, errors
        page.close()
        print('PASS: global search, old history jump and scoped thread search')
    finally:
        call(path,a,'DELETE')


def main():
    admin=call('/auth/login',json={'username':'admin','password':os.environ['ADMIN_PASSWORD']})['access_token']
    alice,a,_=account(admin)
    _,_,bid=account(admin)
    try:
        with sync_playwright() as pw:
            browser=pw.chromium.launch(executable_path=os.getenv('CHROMIUM_PATH'))
            try:
                exercise(browser,alice,a,bid)
            finally:
                browser.close()
    finally:
        for token in users:
            api.delete('/users/me',headers={'Authorization':'Bearer '+token})
        api.close()


if __name__ == '__main__':
    main()
