"""Upload and download private files without image preview requests."""
import os

from playwright.sync_api import expect, sync_playwright

from tests.browser.support import sign_in
from tests.browser.support import account, api, call, users


def exercise(browser, alice, bob, a, bid):
    errors = []
    group = call('/chats/group',a,json={'name':'File UI','member_ids':[bid]})['id']
    path = f'/chats/{group}'
    try:
        first = sign_in(browser, alice, errors)
        second = sign_in(browser, bob, errors)
        first.locator('aside').get_by_text('File UI',exact=True).click()
        second.locator('aside').get_by_text('File UI',exact=True).click()
        file = {'name':'test-note.txt','mimeType':'text/plain','buffer':b'private attachment proof'}
        downloads = []
        uploads = []
        first.on("request", lambda r: uploads.append(r.url.rsplit("/", 1)[-1]) if r.method == "POST" and r.url.endswith(("/media/reuse", "/media/files")) else None)
        second.on('request',lambda r: downloads.append(r.url) if r.url.endswith('.bin') else None)
        first.locator('.chat-area input[type=file]').set_input_files(file)
        expect(first.get_by_text('test-note.txt',exact=False)).to_be_visible()
        editor = first.locator('.chat-area textarea')
        editor.fill('File message')
        first.locator('.chat-area').get_by_title('Отправить',exact=True).click()
        hit = second.get_by_role('button',name='Скачать test-note.txt')
        expect(hit).to_be_visible()
        assert not downloads
        with second.expect_download() as download:
            hit.click()
        result = download.value
        assert result.suggested_filename == file['name']
        assert result.path().read_bytes() == file['buffer']
        root = next(m for m in call(path+'/messages?mark_read=false',a,'GET')['messages'] if m['content']=='File message')
        first.locator(f'[data-msg-id="{root["id"]}"]').hover()
        first.locator(f'[data-msg-id="{root["id"]}"]').get_by_title('Ответить в треде').click()
        panel = first.locator('section[aria-label="Треды"]')
        panel.locator('input[type=file]').set_input_files({'name':'thread-note.txt','mimeType':'text/plain','buffer':file['buffer']})
        expect(panel.get_by_text('thread-note.txt',exact=True)).to_be_visible()
        panel.get_by_role('button',name='Отправить',exact=True).click()
        expect(panel.get_by_role('button',name='Скачать thread-note.txt')).to_be_visible()
        assert uploads == ["reuse","files","reuse"], uploads
        with first.expect_download() as second_download:
            panel.get_by_role('button',name='Скачать thread-note.txt').click()
        assert second_download.value.suggested_filename == "thread-note.txt"
        assert second_download.value.path().read_bytes() == file["buffer"]
        assert not errors, errors
        first.close()
        second.close()
        print('PASS: timeline and thread upload, repeat sends SHA hint only, separate file names, private download, no automatic file fetch')
    finally:
        call(path,a,'DELETE')


def main():
    admin=call('/auth/login',json={'username':'admin','password':os.environ['ADMIN_PASSWORD']})['access_token']
    alice,a,_=account(admin)
    bob,_,bid=account(admin)
    try:
        with sync_playwright() as pw:
            browser=pw.chromium.launch(executable_path=os.getenv('CHROMIUM_PATH'))
            try:
                exercise(browser,alice,bob,a,bid)
            finally:
                browser.close()
    finally:
        for token in users:
            api.delete('/users/me',headers={'Authorization':'Bearer '+token})
        api.close()


if __name__ == '__main__':
    main()
