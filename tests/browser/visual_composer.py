"""Opt-in visual Markdown editor: actual DOM, stored source and shared composers."""
import base64
import os
import re
from pathlib import Path

from playwright.sync_api import expect, sync_playwright
from tests.browser.composer_formatting import show_toolbar
from tests.browser.support import account, call, cleanup_users, sign_in, message_action, photo, WEB, user_password


def snapshot(page, name):
    folder=os.getenv('QA_STYLE_SCREENSHOTS')
    if folder:
        Path(folder).mkdir(parents=True,exist_ok=True)
        page.screenshot(path=str(Path(folder)/(name+'.png')))


def toggle(scope, visual):
    button=show_toolbar(scope).get_by_role('button',name='Визуальный режим',exact=True)
    button.click()
    expect(button).to_have_attribute('aria-pressed',str(visual).lower())
    return scope.locator('.cm-content' if visual else 'textarea')


def run_case(browser,alice,a,bob,b,cid,root,errors,mobile,device=None):
    if device:
        page=browser.new_page(**device)
        page.set_default_timeout(12000)
        page.on('pageerror',lambda error:errors.append(str(error)))
        page.goto(WEB)
        page.get_by_placeholder('admin').fill(alice)
        page.locator('input[type="password"]').fill(user_password)
        page.get_by_text('Войти',exact=True).click()
        page.get_by_title('Профиль',exact=True).wait_for()
    else:
        page=sign_in(browser,alice,errors)
        if mobile:
            page.set_viewport_size({'width':390,'height':844})
    modifier='Meta' if page.evaluate('(/Mac/.test(navigator.platform)||(/Apple Computer/.test(navigator.vendor)&&(/Mobile\\/\\w+/.test(navigator.userAgent)||navigator.maxTouchPoints>2)))') else 'Control'
    try:
        page.locator('aside').get_by_text('Visual editor QA',exact=True).click()
        timeline=page.locator('[data-composer="timeline"]')
        source=timeline.locator('textarea')
        # The default and fallback stay source Markdown, not HTML.
        source.fill('one\ntwo\nthree')
        field=toggle(timeline,True)
        expect(field.locator('.cm-line')).to_have_count(3)
        source=toggle(timeline,False)
        expect(source).to_have_value('one\ntwo\nthree')
        assert source.evaluate('el=>el.clientHeight>=Math.min(el.scrollHeight,120)')
        text='Bold nested '+('WebKit' if device else 'mobile' if mobile else 'desktop')
        source.fill(text)
        source.evaluate('el=>el.setSelectionRange(0,el.value.length)')
        field=toggle(timeline,True)
        expect(field).to_be_focused()
        tools=show_toolbar(timeline)
        tools.get_by_role('button',name='Жирный текст',exact=True).click()
        expect(field.locator('.cm-strong').filter(has_text=text)).to_be_visible()
        assert field.inner_text()==text,field.inner_text()
        tools.get_by_role('button',name='Курсив',exact=True).click()
        expect(field.locator('.cm-em').filter(has_text=text)).to_be_visible()
        expect(field.locator('.cm-strong').filter(has_text=text)).to_be_visible()
        source=toggle(timeline,False)
        expect(source).to_have_value('**_'+text+'_**')
        assert source.evaluate('el=>el.value.slice(el.selectionStart,el.selectionEnd)')==text
        field=toggle(timeline,True)
        if not mobile:
            # One independent toolbar change must survive undo and redo.
            tools.get_by_role('button',name='Курсив',exact=True).click()
            expect(field.locator('.cm-em')).to_have_count(0)
            field.press('Control+z')
            expect(field.locator('.cm-em').filter(has_text=text)).to_be_visible()
            field.press('Control+Shift+z')
            expect(field.locator('.cm-em')).to_have_count(0)
            field.press('Control+z')
            expect(field.locator('.cm-em').filter(has_text=text)).to_be_visible()
            source=toggle(timeline,False)
            expect(source).to_have_value('**_'+text+'_**')
            # Native undo/redo may select a changed delimiter as well; explicitly
            # select the label again before applying the next nested style.
            source.evaluate('el=>el.setSelectionRange(3,el.value.length-3)')
            field=toggle(timeline,True)
        tools.get_by_role('button',name='Зачёркнутый текст',exact=True).click()
        expect(field.locator('.cm-del').filter(has_text=text)).to_be_visible()
        assert field.inner_text()==text
        snapshot(page,'visual-composer-webkit-iphone' if device else 'visual-composer-mobile' if mobile else 'visual-composer-desktop')
        axe_path=os.getenv('QA_VISUAL_AXE')
        if axe_path:
            page.add_script_tag(path=axe_path)
            findings=page.evaluate("async ()=> (await axe.run()).violations.map(v=>({id:v.id,impact:v.impact}))")
            assert not findings,findings
        timeline.get_by_role('button',name='Отправить',exact=True).click()
        expect(page.locator('[data-msg-id]').filter(has_text=text).locator('strong em del')).to_have_text(text)
        path=f'/chats/{cid}'
        messages=call(path+'/messages?scope=timeline&mark_read=false',a,'GET')['messages']
        assert any(m['content']=='**_~~'+text+'~~_**' for m in messages),messages
        expect(field.locator('.cm-placeholder')).to_be_visible()
        if not mobile:
            field.press('Control+z')
            expect(field.locator('.cm-placeholder')).to_be_visible()
            # Source fallback proves send reset the undo history, not merely a
            # visual placeholder appearing over nonempty text.
            source=toggle(timeline,False)
            expect(source).to_have_value('')
            field=toggle(timeline,True)

        if not device:
            # Chromium's actual composition protocol, not merely simulated typing:
            # while composing Enter must not send, and committed text survives the
            # mode transition. Physical Android/iOS keyboards still need pilot QA.
            field.click()
            cdp=page.context.new_cdp_session(page)
            try:
                cdp.send('Input.imeSetComposition',{'text':'テ','selectionStart':1,'selectionEnd':1})
                field.evaluate("""el=>el.dispatchEvent(new KeyboardEvent('keydown',{key:'Enter',isComposing:true,bubbles:true,cancelable:true}))""")
                cdp.send('Input.imeSetComposition',{'text':'テスト','selectionStart':3,'selectionEnd':3})
                cdp.send('Input.insertText',{'text':'テスト'})
                expect(field).to_have_text('テスト')
                source=toggle(timeline,False)
                expect(source).to_have_value('テスト')
                source.fill('')
                field=toggle(timeline,True)
            finally:
                cdp.detach()

        # A collapsed toolbar selection creates a pending style. Typing in
        # that field immediately produces rendered bold, not markup symbols.
        field.click()
        tools.get_by_role('button',name='Жирный текст',exact=True).click()
        page.keyboard.insert_text('instant bold')
        expect(field.locator('.cm-strong')).to_have_text('instant bold')
        source=toggle(timeline,False)
        expect(source).to_have_value('**instant bold**')
        source.fill('')
        field=toggle(timeline,True)

        # URL editing selects/exposes the destination, but never builds an anchor in the editable DOM.
        field.click()
        page.keyboard.insert_text('Docs link')
        field.press(modifier+'+a')
        page.wait_for_function("window.getSelection()?.toString()==='Docs link'")
        tools.get_by_role('button',name='Ссылка',exact=True).click()
        page.keyboard.insert_text('https://example.test/docs')
        expect(field.locator('.cm-link')).to_have_text('Docs link')
        expect(field.locator('a')).to_have_count(0)
        source=toggle(timeline,False)
        expect(source).to_have_value('[Docs link](https://example.test/docs)')
        # Reopen an existing link and edit its address without changing label
        # or title. The visual selection exposes only the editable source range.
        source.fill('[Docs link](https://example.test/docs "tip")')
        source.evaluate('el=>el.setSelectionRange(1,10)')
        field=toggle(timeline,True)
        tools.get_by_role('button',name='Ссылка',exact=True).click()
        page.keyboard.insert_text('https://example.test/new')
        source=toggle(timeline,False)
        expect(source).to_have_value('[Docs link](https://example.test/new "tip")')
        field=toggle(timeline,True)
        timeline.get_by_role('button',name='Отправить',exact=True).click()
        link=page.get_by_role('link',name='Docs link',exact=True).last
        expect(link).to_have_attribute('href','https://example.test/new')
        expect(link).to_have_attribute('title','tip')

        # Rich HTML pasted into the contenteditable is plain source only.
        field.click()
        field.evaluate("""el => { const data=new DataTransfer();
          data.setData('text/plain','safe 🐭');data.setData('text/html','<img src=x onerror=alert(1)><b>safe</b>');
          el.dispatchEvent(new ClipboardEvent('paste',{clipboardData:data,bubbles:true,cancelable:true}));
        }""")
        expect(field).to_have_text('safe 🐭')
        expect(field.locator('img')).to_have_count(0)
        payload=' [x](javascript:alert(1))'
        field.evaluate("""(el,payload)=>{const data=new DataTransfer();data.setData('text/plain',payload);
          el.dispatchEvent(new ClipboardEvent('paste',{clipboardData:data,bubbles:true,cancelable:true}));}""",payload)
        expect(field).to_have_text('safe 🐭'+payload)
        expect(field.locator('.cm-link,a')).to_have_count(0)
        source=toggle(timeline,False)
        expect(source).to_have_value('safe 🐭'+payload)
        source.fill('Main draft remains separate')

        # Equivalent mention selection in the thread controlled editor.
        row=page.locator(f'[data-msg-id="{root}"]')
        message_action(page,row,'Ответить в треде').click()
        panel=page.get_by_role('region',name='Треды')
        thread=panel.locator('[data-composer="thread"]')
        field=toggle(thread,True)
        field.click()
        page.keyboard.insert_text('@'+bob[:6])
        option=panel.get_by_role('option',name=re.compile(re.escape(bob)))
        expect(option).to_be_visible()
        option.click()
        thread.get_by_role('button',name='Эмодзи',exact=True).click()
        picker=thread.locator('em-emoji-picker')
        picker.locator('input[type=search]').fill('rocket')
        picker.get_by_role('button',name='🚀',exact=True).first.click()
        source=toggle(thread,False)
        expect(source).to_have_value('@'+bob+' 🚀')
        source.fill('code with 🐭')
        source.evaluate('el=>el.setSelectionRange(0,el.value.length)')
        field=toggle(thread,True)
        show_toolbar(thread).get_by_role('button',name='Строчный код',exact=True).click()
        expect(field.locator('.cm-code')).to_have_text('code with 🐭')
        # The contenteditable's clipboard handler must not intercept a thread
        # image or pass it to the timeline's document-level paste handler.
        field.evaluate("""(el,encoded)=>{const bytes=Uint8Array.from(atob(encoded),c=>c.charCodeAt(0));
          const data=new DataTransfer();data.items.add(new File([bytes],'visual-thread.png',{type:'image/png'}));
          el.dispatchEvent(new ClipboardEvent('paste',{clipboardData:data,bubbles:true,cancelable:true}));}""",base64.b64encode(photo.getvalue()).decode())
        expect(thread.locator('form img[alt="visual-thread.png"]')).to_be_visible()
        expect(timeline.locator('form img[alt="visual-thread.png"]')).to_have_count(0)
        thread.get_by_role('button',name='Отправить',exact=True).click()
        reply=panel.locator('[data-thread-message-id]').filter(has_text='code with 🐭').last
        expect(reply.locator('code')).to_have_text('code with 🐭')
        reply_id=reply.get_attribute('data-thread-message-id')
        reply=panel.locator(f'[data-thread-message-id="{reply_id}"]')
        expect(timeline.locator('textarea')).to_have_value('Main draft remains separate')
        # Inline editing shares the same optional mode and safe actual source.
        if mobile:
            reply.get_by_role('button',name='Действия с сообщением',exact=True).click()
            page.get_by_role('dialog',name='Действия с сообщением',exact=True).get_by_role('button',name='Редактировать',exact=True).click()
        else:
            reply.hover()
            reply.get_by_role('button',name='Действия с сообщением',exact=True).click()
            page.get_by_role('button',name='Редактировать',exact=True).click()
        inline=reply.locator('[data-inline-editor]')
        old=inline.locator('textarea')
        expect(old).to_have_value('`code with 🐭`')
        old.fill('new inline')
        old.evaluate('el=>el.setSelectionRange(0,el.value.length)')
        field=toggle(inline,True)
        show_toolbar(inline).get_by_role('button',name='Жирный текст',exact=True).click()
        expect(field.locator('.cm-strong')).to_have_text('new inline')
        inline.get_by_role('button',name='Сохранить',exact=True).click()
        expect(reply.locator('strong').filter(has_text='new inline')).to_have_text('new inline')
        panel.get_by_role('button',name='Закрыть треды').click()
        # The visual editor updates the same draft store and reload shows it
        # as exact source even though visual mode defaults back to Markdown.
        expect(timeline.locator('textarea')).to_have_value('Main draft remains separate')
        field=toggle(timeline,True)
        field.click()
        field.press(modifier+'+a')
        page.keyboard.insert_text('draft **visual**')
        expect(field.locator('.cm-strong')).to_have_text('visual')
        page.reload()
        page.get_by_title('Профиль',exact=True).wait_for(state='attached')
        chat_item=page.locator('aside').get_by_text('Visual editor QA',exact=True)
        chat_item.wait_for(state='attached')
        if chat_item.is_visible():
            chat_item.click()
        expect(page.locator('[data-composer="timeline"] textarea')).to_have_value('draft **visual**')
        # Clear the draft before signing out so the mobile iteration starts
        # clean and only the deliberate stored messages remain.
        page.locator('[data-composer="timeline"] textarea').fill('')
        assert page.evaluate('document.documentElement.scrollWidth <= document.documentElement.clientWidth')
        assert not errors,errors
    finally:
        page.close()


def main():
    admin=call('/auth/login',json={'username':'admin','password':os.environ['ADMIN_PASSWORD']})['access_token']
    alice,a,_=account(admin)
    bob,b,bid=account(admin)
    cid=call('/chats/group',a,json={'name':'Visual editor QA','member_ids':[bid]})['id']
    root=call(f'/chats/{cid}/messages',b,json={'content':'Visual thread root'})['id']
    errors=[]
    try:
        with sync_playwright() as pw:
            browser=pw.chromium.launch(executable_path=os.getenv('CHROMIUM_PATH'))
            try:
                for mobile in (False,True):
                    run_case(browser,alice,a,bob,b,cid,root,errors,mobile)
            finally:
                browser.close()
            if os.getenv('QA_VISUAL_WEBKIT')=='1':
                browser=pw.webkit.launch()
                try:
                    run_case(browser,alice,a,bob,b,cid,root,errors,True,pw.devices['iPhone 13'])
                    print('PASS: additional actual WebKit iPhone emulation')
                finally:
                    browser.close()
        print('PASS: opt-in visual editor desktop/mobile, nested styles, undo/redo, exact source, IME, links, plain paste, mentions, emoji, image paste isolation, thread and inline edit, persisted draft')
    finally:
        call(f'/chats/{cid}',a,'DELETE')
        cleanup_users()


if __name__=='__main__':
    main()
