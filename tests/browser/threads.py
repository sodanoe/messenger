"""Exercise separate thread UI, realtime and deleted anchors on a local stack."""

import os

from playwright.sync_api import expect, sync_playwright

from tests.browser.support import sign_in
from tests.browser.support import account, api, call, photo, users


def exercise(browser, alice, bob, a, b, bid):
    errors = []
    cid = call('/chats/group', a, json={'name':'Thread UI smoke','member_ids':[bid]})['id']
    path = f'/chats/{cid}'
    try:
        root = call(path+'/messages', a, json={'content':'Root in main timeline'})['id']
        first = sign_in(browser, alice, errors)
        second = sign_in(browser, bob, errors)
        for page in (first, second):
            page.locator('aside').get_by_text('Thread UI smoke', exact=True).click()
            page.locator(f'[data-msg-id="{root}"]').wait_for()
            page.locator(f'[data-msg-id="{root}"]').hover()
            page.locator(f'[data-msg-id="{root}"]').get_by_title('Ответить в треде').click()
            expect(page.locator('section[aria-label="Треды"]').get_by_text('Root in main timeline', exact=True)).to_be_visible()
        panel_a = first.locator('section[aria-label="Треды"]')
        panel_b = second.locator('section[aria-label="Треды"]')
        # Desktop header remains interactive while the thread stays open.
        header_actions = first.locator('[data-chat-actions="ready"] button')
        for action in header_actions.all():
            if action.is_visible() and action.is_enabled():
                action.click(trial=True)
        assert panel_a.bounding_box()["y"] >= header_actions.first.bounding_box()["y"] + header_actions.first.bounding_box()["height"]

        panel_a.get_by_label('Ответ в треде').fill('Thread draft')
        panel_a.get_by_label('Закрыть треды').click()
        first.locator(f'[data-msg-id="{root}"]').hover()
        first.locator(f'[data-msg-id="{root}"]').get_by_title('Ответить в треде').click()
        expect(panel_a.get_by_label('Ответ в треде')).to_have_value('Thread draft')
        panel_a.get_by_label('Ответ в треде').fill('A private thread reply')
        panel_a.get_by_role('button',name='Отправить',exact=True).click()
        expect(panel_b.get_by_text('A private thread reply', exact=True)).to_be_visible()
        expect(second.locator('[data-message-scroll]').get_by_text('A private thread reply', exact=True)).to_have_count(0)
        expect(first.locator(f'[data-msg-id="{root}"]').get_by_title('Ответить в треде')).to_have_text('Ответов: 1')
        # The same reaction picker/toggle works on a thread reply and both clients see removal.
        reply_b = panel_b.locator('article').filter(has_text='A private thread reply')
        reply_a = panel_a.locator('article').filter(has_text='A private thread reply')
        for emoji in ('❤️', '👍'):
            reply_b.get_by_role('button',name='Добавить реакцию',exact=True).click()
            second.get_by_role('group',name='Популярные реакции').get_by_role('button',name=emoji,exact=True).click()
            expect(reply_b.get_by_title('Снять реакцию '+emoji,exact=True)).to_be_visible()
            expect(reply_a.get_by_title('Добавить реакцию '+emoji,exact=True)).to_be_visible()
            reply_b.get_by_title('Снять реакцию '+emoji,exact=True).click()
            expect(reply_b.get_by_title('Снять реакцию '+emoji,exact=True)).to_have_count(0)
            expect(reply_a.get_by_title('Добавить реакцию '+emoji,exact=True)).to_have_count(0)
        panel_b.get_by_label('Ответ в треде').fill('Thread reply with image')
        panel_b.locator('input[type="file"]').set_input_files({'name':'thread.png','mimeType':'image/png','buffer':photo.getvalue()})
        expect(panel_b.locator('form img')).to_be_visible()
        panel_b.get_by_role('button',name='Отправить',exact=True).click()
        expect(panel_a.get_by_text('Thread reply with image', exact=True)).to_be_visible()
        expect(panel_a.locator('article').filter(has_text='Thread reply with image').get_by_role('img')).to_be_visible()
        photo_preview = panel_a.locator('article').filter(has_text='Thread reply with image').locator('img[alt="Фото"]')
        expect(photo_preview).to_be_visible()
        photo_preview.click()
        viewer = first.get_by_role('dialog', name='Фото', exact=True)
        expect(viewer).to_be_visible()
        assert viewer.locator('img').get_attribute('src') == photo_preview.get_attribute('src')
        assert viewer.bounding_box()['width'] == first.viewport_size['width']
        first.keyboard.press('Escape')
        expect(viewer).to_have_count(0)
        expect(panel_a).to_be_visible()
        expect(photo_preview).to_be_focused()
        photo_preview.press('Enter')
        viewer.get_by_role('button', name='Закрыть', exact=True).click()
        expect(viewer).to_have_count(0)

        expect(first.locator('[data-message-scroll]').get_by_text('Thread reply with image',exact=True)).to_have_count(0)
        # Root deletion removes the original from the timeline, but not replies or discovery.
        call(path+f'/messages/{root}',a,'DELETE')
        expect(panel_b.get_by_text('Исходное сообщение удалено',exact=True)).to_be_visible()
        expect(panel_b.get_by_text('A private thread reply',exact=True)).to_be_visible()
        panel_b.get_by_label('К списку тредов').click()
        panel_b.get_by_role('button').filter(has_text='Исходное сообщение удалено').click()
        expect(panel_b.get_by_text('Thread reply with image',exact=True)).to_be_visible()
        assert not errors, errors
        print('PASS: thread UI distinct timeline, draft, realtime reply, image, add/remove multiple reactions, deleted root and thread discovery')
        first.close()
        second.close()
    finally:
        call(path,a,'DELETE')


def main():
    admin = call('/auth/login',json={'username':'admin','password':os.environ['ADMIN_PASSWORD']})['access_token']
    alice, a, _ = account(admin)
    bob, b, bid = account(admin)
    try:
        with sync_playwright() as pw:
            browser = pw.chromium.launch(executable_path=os.getenv('CHROMIUM_PATH'))
            try:
                exercise(browser, alice, bob, a, b, bid)
            finally:
                browser.close()
    finally:
        for token in users:
            api.delete('/users/me',headers={'Authorization':'Bearer '+token})
        api.close()


if __name__ == '__main__':
    main()
