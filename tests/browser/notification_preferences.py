"""Sync actual preferences across browsers and verify notification delivery policy."""
import os

from playwright.sync_api import expect, sync_playwright

from tests.browser.support import account, api, call, cleanup_users, sign_in

NOTIFICATIONS = """() => {
    window.qaNotices = [];
    class MockNotification {
        static permission = 'granted';
        static requestPermission() { return Promise.resolve('granted'); }
        constructor(title, options) { window.qaNotices.push({title,body:options.body}); }
        close() {}
    }
    Object.defineProperty(window,'Notification',{value:MockNotification,configurable:true});
    ServiceWorkerRegistration.prototype.showNotification = async function(title,options) {window.qaNotices.push({title,body:options.body});};
}"""


def main():
    admin = call('/auth/login',json={'username':'admin','password':os.environ['ADMIN_PASSWORD']})['access_token']
    alice,a,aid = account(admin)
    bob,b,bid = account(admin)
    cid = call('/chats/group',a,json={'name':'Notifications QA','member_ids':[bid]})['id']
    call('/contacts',a,json={'username':bob})
    direct=call('/chats/direct',a,json={'user_id':bid})['id']
    errors=[]
    try:
        with sync_playwright() as pw:
            browser=pw.chromium.launch(executable_path=os.getenv('CHROMIUM_PATH'))
            try:
                first=sign_in(browser,alice,errors)
                second=sign_in(browser,alice,errors)
                for page in (first,second):
                    page.add_init_script('('+NOTIFICATIONS+')()')
                first.evaluate("([uid,cid]) => {localStorage.setItem('notifications:'+uid,'off');localStorage.setItem('muted:'+uid+':'+cid,'yes');}",[aid,cid])
                first.reload()
                first.get_by_title('Профиль',exact=True).wait_for()
                def muted_row(page):
                    return page.locator('aside button[data-muted="true"]').filter(has_text='Notifications QA')
                expect(muted_row(first)).to_be_visible()
                def settings(page):
                    page.get_by_title('Профиль',exact=True).click()
                    page.get_by_text('Настройки',exact=True).click()
                    return page.get_by_label('Режим уведомлений',exact=True)
                mode1=settings(first)
                expect(mode1).to_have_value('off')
                second.reload()
                expect(second.get_by_title('Профиль',exact=True)).to_be_visible()
                expect(muted_row(second)).to_be_visible()
                mode2=settings(second)
                expect(mode2).to_have_value('off')
                mode1.select_option('mentions')
                expect(mode2).to_have_value('mentions')
                assert call('/users/me/notifications',a,'GET')['notification_level']=='mentions'
                # The server setting wins over a stale local switch.
                first.evaluate("id => localStorage.setItem('notifications:'+id,'off')",aid)
                first.reload()
                expect(first.get_by_title('Профиль',exact=True)).to_be_visible()
                expect(settings(first)).to_have_value('mentions')
                first.get_by_title('Профиль',exact=True).click()
                second.get_by_title('Профиль',exact=True).click()
                # Mentions cannot override an explicit per-chat mute.
                call(f'/chats/{cid}/messages',b,json={'content':f'@{alice} muted mention'})
                first.wait_for_timeout(600)
                assert first.evaluate('qaNotices.length')==0
                second.set_viewport_size({'width':390,'height':844})
                second.locator('aside').get_by_text('Notifications QA',exact=True).click()
                second.get_by_role('button',name='Действия чата',exact=True).click()
                second.get_by_role('dialog',name='Действия чата').get_by_role('button',name='Профиль группы',exact=True).click()
                second.get_by_role('button',name='Включить уведомления чата',exact=True).click()
                expect(second.get_by_role('button',name='Отключить уведомления чата',exact=True)).to_be_visible()
                expect(muted_row(first)).to_have_count(0)
                assert next(c for c in call('/chats/',a,'GET')['chats'] if c['id']==cid)['notifications_muted'] is False
                call(f'/chats/{cid}/messages',b,json={'content':'Ordinary channel message'})
                first.wait_for_timeout(500)
                assert first.evaluate('qaNotices.length')==0
                call(f'/chats/{cid}/messages',b,json={'content':f'@{alice} actual mention'})
                first.wait_for_function('qaNotices.length === 1')
                call(f'/chats/{direct}/messages',b,json={'content':'Direct message'})
                first.wait_for_function('qaNotices.length === 2')
                # Active timeline suppresses alerts only while the page is visible.
                mode1=settings(first)
                mode1.select_option('all')
                expect(mode1).to_have_value('all')
                first.get_by_title('Профиль',exact=True).click()
                first.locator('aside').get_by_text('Notifications QA',exact=True).click()
                expect(first.locator('[data-msg-id]').filter(has_text='Ordinary channel message')).to_be_visible()
                first.evaluate("Object.defineProperty(document,'hidden',{configurable:true,get:()=>true});")
                call(f'/chats/{cid}/messages',b,json={'content':'Hidden current chat'})
                first.wait_for_function('qaNotices.length === 3')
                first.evaluate("delete document.hidden")
                mode1=settings(first)
                mode1.select_option('off')
                expect(mode1).to_have_value('off')
                call(f'/chats/{direct}/messages',b,json={'content':'Globally muted DM'})
                first.wait_for_timeout(500)
                assert first.evaluate('qaNotices.length')==3
                assert call('/users/me/notifications',b,'GET')['notification_level'] is None
                assert not errors,errors
                print('PASS: legacy import, server priority, cross-device settings, mobile unmute, mentions/DM/off and hidden chat')
            finally:
                browser.close()
    finally:
        for chat in (cid,direct):
            api.delete(f'/chats/{chat}',headers={'Authorization':'Bearer '+a})
        cleanup_users()


if __name__ == '__main__':
    main()
