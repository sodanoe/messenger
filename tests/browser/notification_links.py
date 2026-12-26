"""Notification clicks resolve the target, preserve drafts and enforce membership."""
import os
import json
from pathlib import Path

from playwright.sync_api import expect, sync_playwright

from tests.browser.support import account, api, call, cleanup_users, sign_in

MOCK = """() => {
    window.qaNotices = [];
    class MockNotification {
        static permission = 'default';
        static requestPermission() { MockNotification.permission='granted'; return Promise.resolve('granted'); }
        constructor(title, options) { this.title=title; this.options=options; window.qaNotices.push(this); }
        close() { this.closed=true; }
    }
    Object.defineProperty(window,'Notification',{value:MockNotification,configurable:true});
    // Exercise the non-worker display fallback as well as an actual worker
    // message handoff below; no operating-system notification is needed.
    ServiceWorkerRegistration.prototype.showNotification = async function() { throw new Error('test fallback'); };
}"""


def main():
    admin = call('/auth/login',json={'username':'admin','password':os.environ['ADMIN_PASSWORD']})['access_token']
    alice,a,_=account(admin)
    _,b,bid=account(admin)
    target=call('/chats/group',a,json={'name':'Notification target QA','member_ids':[bid]})['id']
    draft=call('/chats/group',a,json={'name':'Notification draft QA','member_ids':[bid]})['id']
    private=call('/chats/group',b,json={'name':'Private notification QA','member_ids':[]})['id']
    path=f'/chats/{target}'
    root=call(path+'/messages',b,json={'content':'Root for notification'})['id']
    secret=call(f'/chats/{private}/messages',b,json={'content':'Private forbidden target'})['id']
    errors=[]
    try:
        with sync_playwright() as pw:
            browser=pw.chromium.launch(executable_path=os.getenv('CHROMIUM_PATH'))
            try:
                page=sign_in(browser,alice,errors)
                page.add_init_script('('+MOCK+')()')
                page.reload()
                page.get_by_title('Профиль',exact=True).click()
                page.get_by_text('Настройки',exact=True).click()
                page.get_by_role('button',name='Разрешить',exact=True).click()
                expect(page.get_by_text('Разрешены',exact=True)).to_be_visible()
                page.get_by_title('Профиль',exact=True).click()
                def open_draft():
                    page.locator('aside').get_by_text('Notification draft QA',exact=True).click()
                def wait_notice(count):
                    page.wait_for_function('count => qaNotices.length >= count',arg=count)
                def click_notice(index):
                    page.evaluate('index => qaNotices[index].onclick()',index)
                open_draft()
                editor=page.locator('.chat-area textarea').first
                editor.fill('Do not lose this draft')
                mid=call(path+'/messages',b,json={'content':'Click this exact message'})['id']
                wait_notice(1)
                data=page.evaluate('qaNotices[0].options')
                assert data['data']=={'chatId':target,'messageId':mid}
                assert data['tag']==f'messenger-chat-{target}'
                assert data['icon']==json.loads(Path('frontend/src/branding.json').read_text())['icon_192']
                click_notice(0)
                expect(page.locator(f'[data-msg-id="{mid}"]')).to_be_visible()
                open_draft()
                expect(editor).to_have_value('Do not lose this draft')
                reply=call(path+'/messages',b,json={'content':'Notification thread reply','thread_root_id':root})['id']
                wait_notice(2)
                page.set_viewport_size({'width':390,'height':844})
                click_notice(1)
                panel=page.get_by_role('region',name='Треды',exact=True)
                expect(panel.get_by_text('Notification thread reply',exact=True)).to_be_visible()
                assert page.evaluate('qaNotices[1].options.data')=={'chatId':target,'messageId':reply}
                panel.get_by_label('Закрыть треды').click()
                page.locator('.chat-area').get_by_role('button',name='Назад к чатам',exact=True).click()
                open_draft()
                expect(editor).to_have_value('Do not lose this draft')
                deleted=call(path+'/messages',b,json={'content':'Delete before notification click'})['id']
                wait_notice(3)
                call(path+f'/messages/{deleted}',b,'DELETE')
                click_notice(2)
                page.wait_for_function("location.hash === ''")
                expect(page.get_by_text('Сообщение недоступно',exact=True)).to_be_visible()
                expect(editor).to_have_value('Do not lose this draft')
                expect(page.get_by_text('Сообщение недоступно',exact=True)).to_have_count(0,timeout=8000)

                # The actual service worker posts IDs over a MessageChannel;
                # its source is validated by App before acknowledging the click.
                page.evaluate('navigator.serviceWorker.ready.then(() => true)')
                workers=page.context.service_workers
                assert workers, 'No active app service worker after reload'
                worker=workers[-1]
                def handoff(chat_id,message_id):
                    return worker.evaluate("""async target => {
                        const clients = await self.clients.matchAll({type:'window',includeUncontrolled:true});
                        const page = clients.find(client => new URL(client.url).pathname === '/');
                        return await handOff(page,target);
                    }""",{'chatId':chat_id,'messageId':message_id})
                assert handoff(target,mid)
                expect(page.locator(f'[data-msg-id="{mid}"]')).to_be_visible()
                assert handoff(private,secret)
                page.wait_for_function("location.hash === ''")
                expect(page.get_by_text('Сообщение недоступно',exact=True)).to_be_visible()
                expect(page.locator(f'[data-msg-id="{mid}"]')).to_be_visible()
                expect(page.get_by_text('Private forbidden target',exact=True)).to_have_count(0)
                assert not errors,errors
                print('PASS: browser permission, message/reply clicks, mobile, preserved draft, deleted target and real worker ACL handoff')
            finally:
                browser.close()
    finally:
        for cid,token in ((target,a),(draft,a),(private,b)):
            api.delete(f'/chats/{cid}',headers={'Authorization':'Bearer '+token})
        cleanup_users()


if __name__ == '__main__':
    main()
