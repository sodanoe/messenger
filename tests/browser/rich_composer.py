"""Opt-in real rich-v1 editor gate; run with backend rich writes ENABLED."""
import base64
import os
import re
from pathlib import Path

from playwright.sync_api import expect, sync_playwright
from tests.browser.composer_formatting import show_toolbar
from tests.local.guard import require_local_qa
from tests.browser.support import WEB, user_password, photo, account, call, cleanup_users, message_action, sign_in


def open_rich(scope):
    tools = show_toolbar(scope)
    tools.get_by_role("button", name="Визуальный редактор", exact=True).click()
    field = scope.locator("[data-rich-composer] .ProseMirror")
    expect(field).to_be_visible()
    return field, tools


def empty_field(scope, label):
    field=scope.locator('[data-rich-composer] .ProseMirror')
    expect(field).to_be_visible()
    expect(field).to_have_accessible_name(label)
    expect(field).to_have_attribute('data-empty','true')
    expect(scope.locator('textarea,[data-visual-toggle]')).to_have_count(0)
    geometry=field.evaluate('''el=>{
      const style=getComputedStyle(el,'::before');
      return [el.getBoundingClientRect().height,getComputedStyle(el).padding,style.content,
        style.visibility,style.pointerEvents,el.clientWidth>40];
    }''')
    assert geometry==[24,'0px',f'"{label}"','visible','none',True],geometry
    # Exercise live language updates while this editor instance stays mounted.
    english={'Сообщение…':'Message…','Ответ в треде':'Reply in thread','Редактировать сообщение':'Edit message'}[label]
    for locale,expected in [('en',english),('ru',label)]:
        scope.page.evaluate("lang=>window.dispatchEvent(new StorageEvent('storage',{key:'msng_language',newValue:lang}))",locale)
        expect(field).to_have_accessible_name(expected)
        assert field.evaluate("el=>getComputedStyle(el,'::before').content")==f'"{expected}"'
    return field


def shortcuts(page,timeline,modifier,select_modifier,engine):
    field=empty_field(timeline,'Сообщение…')
    expect(timeline.get_by_role('button',name='Форматирование текста')).to_have_attribute('aria-expanded','false')
    tools=show_toolbar(timeline)
    expect(tools.locator('[data-visual-toggle]')).to_have_count(0)
    field.click()
    field.press_sequentially('**bold **')
    expect(field.locator('strong')).to_have_text('bold')
    assert field.text_content()=='bold '
    field.press('Backspace')
    expect(field).to_have_text('**bold **')
    field.press(select_modifier+'+a')
    field.press('Backspace')
    field.press_sequentially('**a _b_ c**')
    expect(field.locator('strong em')).to_have_text('b')
    field.press(modifier+'+z')
    expect(field).to_have_text('**a b c**')
    field.press(modifier+'+Shift+z')
    expect(field.locator('strong em')).to_have_text('b')
    field.press_sequentially(r' ~~s~~ `@here` [site](https://example.invalid) [bad](javascript:alert(1)) \**lit** **open')
    expect(field.locator('del')).to_have_text('s')
    expect(field.locator('code')).to_have_text('@here')
    expect(field.locator('a')).to_have_attribute('href','https://example.invalid')
    expect(field).to_contain_text(r'[bad](javascript:alert(1)) \**lit** **open')
    with page.expect_response('**/messages/rich') as sent:
        timeline.get_by_role('button',name='Отправить',exact=True).click()
    message=sent.value.json()
    assert message['content_format']=='rich-v1' and not message.get('group_mention') and not message.get('rich_mentions')
    assert message['rich_content']['blocks'][0]['runs'][1]=={'text':'b','marks':[{'type':'bold'},{'type':'italic'}]}
    empty_field(timeline,'Сообщение…')
    field.click()
    field.press_sequentially('2. ')
    expect(field.locator('ol')).to_have_attribute('start','2')
    field.press('Backspace')
    expect(field).to_have_text('2.')
    field.press(select_modifier+'+a')
    field.press('Backspace')
    field.press_sequentially('```js ')
    expect(field.locator('pre')).to_have_attribute('data-rich-language','js')
    field.press_sequentially('**literal**')
    expect(field.locator('pre code')).to_have_text('**literal**')
    with page.expect_response('**/messages/rich') as sent:
        timeline.get_by_role('button',name='Отправить',exact=True).click()
    assert sent.value.json()['rich_content']['blocks']==[{'type':'code_block','language':'js','text':'**literal**'}]
    print('PASS native shortcuts and placeholder',engine,page.viewport_size,flush=True)


def delayed_capability(page,timeline):
    # Hold a real capability response on the next load, not a mock backend.
    page.add_init_script('''{
      if(!sessionStorage.qaHeld){
        sessionStorage.qaHeld='1';const fetch=window.fetch;
        const hold=new Promise(resolve=>window.releaseRich=resolve);
        window.fetch=async function(url,...args){
          const response=await fetch.call(this,url,...args);
          if(String(url).endsWith('/capabilities')) {window.richHeld=true;await hold;}
          return response;
        };
      }
    }''')
    page.reload()
    item=page.locator('aside').get_by_text('Rich editor QA',exact=True)
    item.wait_for(state='attached')
    if item.is_visible():
        item.click()
    page.wait_for_function('()=>window.richHeld')
    legacy=timeline.locator('textarea')
    expect(timeline.get_by_role('button',name='Форматирование текста')).to_have_attribute('aria-expanded','true')
    legacy.fill('Markdown draft **literal**')
    legacy.evaluate('el=>el.setSelectionRange(4,6)')
    page.evaluate('window.releaseRich()')
    expect(timeline.get_by_role('button',name='Визуальный редактор')).to_be_visible()
    expect(legacy).to_be_focused()
    expect(legacy).to_have_value('Markdown draft **literal**')
    assert legacy.evaluate('el=>[el.selectionStart,el.selectionEnd]')==[4,6]


def refresh_capability(page, enabled):
    # Simulate an older server for this tab only; ON always uses the real API.
    # Let the current composer mount its focus listener and settle its prior
    # deduplicated capability check before changing the next response.
    page.evaluate("()=>new Promise(r=>requestAnimationFrame(()=>requestAnimationFrame(r)))")
    if enabled:
        with page.expect_response("**/capabilities") as response:
            page.evaluate("""()=>{
              window.restoreCapability();
              window.dispatchEvent(new Event('focus'));
            }""")
        assert response.value.ok and response.value.json()["rich_v1_write_enabled"] is True
    else:
        page.evaluate("""()=>{
          const original=window.fetch;
          window.__qaCapabilityOffHits=0;
          window.restoreCapability=()=>{window.fetch=original;delete window.restoreCapability;};
          window.fetch=function(url,...args){
            if(String(url).endsWith('/capabilities')){
              window.__qaCapabilityOffHits++;
              return Promise.resolve(new Response('{}',{status:404}));
            }
            return original.call(this,url,...args);
          };
          window.dispatchEvent(new Event('focus'));
        }""")
        page.wait_for_function("window.__qaCapabilityOffHits > 0")
    page.evaluate("()=>new Promise(r=>requestAnimationFrame(()=>requestAnimationFrame(r)))")


def stale_fallback(page,scope,*,thread=False):
    legacy=scope.locator('textarea')
    field=scope.locator('[data-rich-composer] .ProseMirror')
    if thread:
        refresh_capability(page,False)
    legacy.fill('Old **source**')
    if thread:
        refresh_capability(page,True)
    _,tools=open_rich(scope)
    expect(field).to_have_text('')  # Do not create a second draft.
    tools.get_by_role('button',name='Markdown',exact=True).click()
    expect(legacy).to_have_value('Old **source**')
    if thread:
        legacy.fill('')
    else:
        with page.expect_response('**/messages') as sent:
            scope.get_by_role('button',name='Отправить',exact=True).click()
        assert sent.value.ok and sent.value.json()['content']=='Old **source**'
    expect(field).to_be_visible()  # automatic Rich -> subsequent capability loss
    expect(field).to_have_text('')
    focus=scope.get_by_role('button',name='Форматирование текста',exact=True)
    focus.focus()
    refresh_capability(page,False)
    expect(legacy).to_have_value('')
    expect(focus).to_be_focused()
    if not thread:
        legacy.fill('Markdown draft **literal**')
    refresh_capability(page,True)
    if thread:
        expect(field).to_be_visible()
    else:
        expect(legacy).to_have_value('Markdown draft **literal**')


def cached_restore_fallback(page, timeline, token, chat_id):
    """Restore a failed rich send while OFF, then clear or resend without stale CM."""
    from tests.browser.visual_composer import toggle

    legacy=timeline.locator("textarea")
    field=timeline.locator("[data-rich-composer] .ProseMirror")
    send=timeline.get_by_role("button",name="Отправить",exact=True)
    restore=timeline.get_by_role("button",name="Вернуть в поле",exact=True)
    history=f"/chats/{chat_id}/messages?scope=timeline&mark_read=false"
    for retry in (False,True):
        label="cached restore retry" if retry else "cached restore clear"
        expect(field).to_be_visible()
        expect(field).to_have_text("")
        field.click()
        field.press_sequentially("**"+label+"**")
        expect(field.locator("strong")).to_have_text(label)
        # One real server 422, by adding an invalid field to the outgoing
        # wire body. Never fake a response or mutate the saved retry request.
        page.evaluate("""()=>{
          const original=window.fetch;
          window.fetch=function(url,options){
            if(String(url).endsWith('/messages/rich')&&options?.method==='POST'){
              window.fetch=original;
              window.__qaCachedRestoreRequest=JSON.parse(options.body);
              return original.call(this,url,{...options,body:JSON.stringify({...window.__qaCachedRestoreRequest,qa_invalid_field:true})});
            }
            return original.apply(this,arguments);
          };
        }""")
        with page.expect_response("**/messages/rich") as rejected:
            send.click()
        assert rejected.value.status==422
        original=page.evaluate("window.__qaCachedRestoreRequest")
        assert original["content_format"]=="rich-v1"
        assert not any(m["content"]==label for m in call(history,token,"GET")["messages"])
        expect(restore).to_be_visible()
        refresh_capability(page,False)
        expect(legacy).to_have_value("")
        legacy.fill("CM old")
        cm=toggle(timeline,True)
        expect(cm).to_be_focused()
        cm.press("End")
        cm.press_sequentially(" live")
        cm.press("Shift+ArrowLeft")
        cm.press("Shift+ArrowLeft")
        toggle(timeline,False)
        expect(legacy).to_have_value("CM old live")
        assert legacy.evaluate("el=>[el.selectionStart,el.selectionEnd]")==[9,11]
        legacy.fill("")
        assert legacy.input_value()==""
        # Restore from the cached rich component while capability is OFF,
        # not from a new lazy-loaded component or from a nonempty field.
        restore.click()
        expect(field.locator("strong")).to_have_text(label)
        expect(send).to_be_disabled()
        expect(restore).to_have_count(0)
        if retry:
            refresh_capability(page,True)
            expect(send).to_be_enabled()
            with page.expect_response("**/messages/rich") as accepted:
                send.click()
            assert accepted.value.status in (200,201)
            assert accepted.value.request.post_data_json==original
            messages=[m for m in call(history,token,"GET")["messages"] if m["content"]==label]
            assert len(messages)==1 and messages[0]["id"]==accepted.value.json()["id"]
            refresh_capability(page,False)
        else:
            field.press("Control+a")
            field.press("Backspace")
            assert not any(m["content"]==label for m in call(history,token,"GET")["messages"])
        expect(legacy).to_have_value("")
        refresh_capability(page,True)
        expect(field).to_be_visible()
        expect(field).to_have_text("")
        print("PASS cached rich restore while OFF → "+("same exact retry once" if retry else "clear")+", no stale CM",flush=True)


def assert_axe(page):
    path = os.getenv("QA_VISUAL_AXE")
    if path:
        page.add_script_tag(path=path)
        findings=page.evaluate("async ()=> (await axe.run()).violations.map(v=>({id:v.id,targets:v.nodes.map(n=>n.target)}))")
        assert not findings, findings
        print("PASS rich axe: 0 violations",flush=True)


def scenario(browser, alice, a, bob, b, cid, root, errors, mobile=False, device=None, engine="chromium"):
    if device:
        page=browser.new_page(**device)
        page.set_default_timeout(12000)
        page.on("pageerror",lambda e:errors.append(str(e)))
        page.goto(WEB)
        page.get_by_placeholder("admin").fill(alice)
        page.locator("input[type=password]").fill(user_password)
        page.get_by_role("button",name="Войти",exact=True).click()
        expect(page.get_by_title("Профиль",exact=True)).to_be_visible()
    else:
        page=sign_in(browser,alice,errors)
    peer=sign_in(browser,bob,errors)
    page.set_viewport_size({"width":(320 if engine=='webkit' else 360) if mobile else 1366,"height":780})
    # ProseMirror maps Mod from the engine's platform, not the emulated UA.
    modifier="Meta" if page.evaluate("/Mac|iP(hone|[oa]d)/.test(navigator.platform)") else "Control"
    # Native selection keyboard behavior follows the actual engine host, not
    # the iPhone UA string. Linux WebKit iPhone emulation still uses Ctrl+A.
    select_modifier="Meta" if page.evaluate("/Mac/.test(navigator.platform)") else "Control"
    try:
        for target in (page,peer):
            target.locator("aside").get_by_text("Rich editor QA",exact=True).click()
        timeline=page.locator('[data-composer="timeline"]')
        legacy=timeline.locator("textarea")
        shortcuts(page,timeline,modifier,select_modifier,engine)
        if engine=="chromium" and not mobile:
            cached_restore_fallback(page,timeline,a,cid)
        delayed_capability(page,timeline)
        if engine=='chromium' and not mobile:
            stale_fallback(page,timeline)
        field,tools=open_rich(timeline)
        expect(field).to_have_text("")
        # Stored marks include spaces and no source delimiters appear.
        tools.get_by_role("button",name="Жирный текст",exact=True).click()
        page.keyboard.insert_text("bold ")
        page.keyboard.insert_text("space ")
        assert field.locator("strong").text_content()=="bold space "
        tools.get_by_role("button",name="Жирный текст",exact=True).click()
        page.keyboard.insert_text("plain")
        assert field.text_content()=="bold space plain"
        field.press(select_modifier+"+a")
        tools.get_by_role("button",name="Курсив",exact=True).click()
        expect(field.locator("em")).to_have_text(["bold space ", "plain"])
        if not mobile:
            field.press(modifier+"+z")
            expect(field.locator("em")).to_have_count(0)
            field.press(modifier+"+Shift+z")
            expect(field.locator("em")).to_have_text(["bold space ", "plain"])
        # Mode switch cannot erase either nonempty draft.
        tools.get_by_role("button",name="Markdown",exact=True).click()
        expect(legacy).to_have_value("Markdown draft **literal**")
        field,tools=open_rich(timeline)
        expect(field).to_have_text("bold space plain")
        page.reload()
        page.get_by_title("Профиль",exact=True).wait_for(state="attached")
        chat_item=page.locator("aside").get_by_text("Rich editor QA",exact=True)
        chat_item.wait_for(state="attached")
        if chat_item.is_visible():
            chat_item.click()
        field=timeline.locator("[data-rich-composer] .ProseMirror")
        expect(field).to_have_text("bold space plain")
        tools=show_toolbar(timeline)
        # HTML clipboard is always literal text; no pasted anchors/images.
        field.click()
        field.press("End")
        payload=" **literal** <script>"
        field.evaluate("""(el,payload)=>{const data=new DataTransfer();
          data.setData('text/plain',payload);data.setData('text/html','<img src=x onerror=alert(1)><b>unsafe</b>');
          // Firefox deliberately removes injected DataTransfer from untrusted
          // ClipboardEvent; use the same event shape with explicit data for
          // deterministic application-level clipboard handling on all engines.
          const event=new ClipboardEvent('paste',{clipboardData:data,bubbles:true,cancelable:true});
          if(!event.clipboardData?.items.length)Object.defineProperty(event,'clipboardData',{value:data});
          el.dispatchEvent(event);
        }""",payload)
        assert field.text_content()=="bold space plain"+payload
        expect(field.locator("img,script")).to_have_count(0)
        assert_axe(page)
        with page.expect_response("**/messages/rich") as sent:
            timeline.get_by_role("button",name="Отправить",exact=True).click()
        assert sent.value.status==200 or sent.value.status==201
        request=sent.value.request.post_data_json
        assert request["content_format"]=="rich-v1" and "content" not in request
        assert "mentions" not in request
        message=sent.value.json()
        assert message["content"]=="bold space plain"+payload
        assert message["content_format"]=="rich-v1"
        msgid=message["id"]
        row=page.locator(f'[data-msg-id="{msgid}"]')
        other=peer.locator(f'[data-msg-id="{msgid}"]')
        expect(row.locator("[data-rich-content]")).to_contain_text("**literal** <script>")
        expect(other.locator("[data-rich-content] strong")).to_contain_text("bold space")
        expect(other.locator("script,img[src=x]")).to_have_count(0)
        # Rich edit with unchanged projection but changed marks uses CAS.
        row.hover()
        row.get_by_role('button',name='Действия с сообщением',exact=True).click()
        page.get_by_role('dialog',name='Действия с сообщением',exact=True).get_by_role('button',name='Редактировать',exact=True).click()
        editor=row.locator("[data-inline-editor]")
        editfield=editor.locator(".ProseMirror")
        expect(editfield).to_be_visible()
        expect(editfield).to_contain_text('**literal** <script>')
        editfield.press(select_modifier+'+a')
        editfield.press('Backspace')
        empty_field(editor,'Редактировать сообщение')
        editfield.press(modifier+'+z')
        expect(editfield).to_contain_text('**literal** <script>')
        editfield.press(select_modifier+"+a")
        show_toolbar(editor).get_by_role("button",name="Зачёркнутый текст",exact=True).click()
        with page.expect_response(f"**/messages/{msgid}/rich") as edited:
            editor.get_by_role("button",name="Сохранить",exact=True).click()
        assert edited.value.status==200
        assert edited.value.request.post_data_json["expected_content_revision"]==message["content_revision"]
        assert edited.value.json()["content"]==message["content"]
        expect(other.locator("[data-rich-content] del")).to_have_text(["bold space ", "plain"+payload])
        # Link dialog preserves selected visible label, hides href from text,
        # rejects unsafe protocol before a document transaction.
        field=timeline.locator("[data-rich-composer] .ProseMirror")
        field.click()
        page.keyboard.insert_text("Docs link")
        field.press(select_modifier+"+a")
        tools.get_by_role("button",name="Ссылка",exact=True).click()
        dialog=page.get_by_role("dialog",name="Ссылка",exact=True)
        expect(dialog.get_by_label("Текст ссылки",exact=True)).to_have_value("Docs link")
        address=dialog.get_by_label("Адрес ссылки",exact=True)
        address.fill("javascript:alert(1)")
        dialog.get_by_role("button",name="Сохранить",exact=True).click()
        expect(dialog.get_by_role("alert")).to_be_visible()
        address.fill("https://example.invalid/docs")
        dialog.get_by_role("button",name="Сохранить",exact=True).click()
        expect(dialog).to_have_count(0)
        expect(field.locator("a")).to_have_attribute("href","https://example.invalid/docs")
        expect(field).to_have_text("Docs link")
        timeline.get_by_role("button",name="Отправить",exact=True).click()
        expect(peer.locator("[data-rich-content] a").filter(has_text="Docs link").last).to_have_attribute("href","https://example.invalid/docs")
        # A lost/failed response restores exact rich text, not Markdown.
        field.click()
        tools.get_by_role("button",name="Жирный текст",exact=True).click()
        page.keyboard.insert_text("failed styled ")
        # Fault injection at the request transport, not a fake successful UI:
        # WebKit's page.route may miss fetches controlled by the app's service
        # worker. Send one intentionally invalid wire body to the real API,
        # record the original, and restore fetch before the next request.
        page.evaluate("""()=>{const original=window.fetch;
          window.fetch=function(url,options){
            if(String(url).endsWith('/messages/rich')&&options?.method==='POST'){
              window.fetch=original;
              window.__richFaultOriginal=JSON.parse(options.body);
              const body={...window.__richFaultOriginal,qa_invalid_field:true};
              return original.call(this,url,{...options,body:JSON.stringify(body)});
            }
            return original.apply(this,arguments);
          };
        }""")
        with page.expect_response("**/messages/rich") as rejected:
            timeline.get_by_role("button",name="Отправить",exact=True).click()
        assert rejected.value.status==422
        original=page.evaluate("window.__richFaultOriginal")
        assert original["content_format"]=="rich-v1"
        history_path=f"/chats/{cid}/messages?scope=timeline&mark_read=false"
        assert not any(m["content"]=="failed styled " for m in call(history_path,a,"GET")["messages"])
        expect(timeline.get_by_role("button",name="Вернуть в поле",exact=True)).to_be_visible()
        timeline.get_by_role("button",name="Вернуть в поле",exact=True).click()
        assert field.locator("strong").text_content()=="failed styled "
        with page.expect_response("**/messages/rich") as retried:
            timeline.get_by_role("button",name="Отправить",exact=True).click()
        assert retried.value.status in (200,201)
        assert retried.value.request.post_data_json==original
        matches=[m for m in call(history_path,a,"GET")["messages"] if m["content"]=="failed styled "]
        assert len(matches)==1 and matches[0]["id"]==retried.value.json()["id"]
        expect(peer.locator("[data-rich-content] strong").filter(has_text="failed styled")).to_have_count(1)
        # Server-owned actual occurrence spans across marks (underscore username).
        field.click()
        page.keyboard.insert_text("@"+bob[:5])
        option=timeline.get_by_role("option",name=re.compile(re.escape(bob)))
        expect(option).to_be_visible()
        option.click()
        assert field.text_content()=="@"+bob+" "
        with page.expect_response("**/messages/rich") as mentioned:
            timeline.get_by_role("button",name="Отправить",exact=True).click()
        mention=mentioned.value.json()
        assert any(item["username"]==bob for item in mention["rich_mentions"])
        expect(peer.locator(f'[data-msg-id="{mention["id"]}"] [data-mention="{bob}"]')).to_be_visible()
        if not mobile and engine=='chromium':
            # Actual Chromium native composition; Enter while composing is not send.
            field.click()
            cdp=page.context.new_cdp_session(page)
            try:
                field.press_sequentially('**')
                cdp.send('Input.imeSetComposition',{'text':'テ','selectionStart':1,'selectionEnd':1})
                field.evaluate("el=>el.dispatchEvent(new KeyboardEvent('keydown',{key:'Enter',isComposing:true,bubbles:true,cancelable:true}))")
                cdp.send('Input.imeSetComposition',{'text':'テスト','selectionStart':3,'selectionEnd':3})
                cdp.send('Input.insertText',{'text':'テスト'})
                expect(field).to_have_text('**テスト')
                field.press_sequentially('**')
                expect(field.locator('strong')).to_have_text('テスト')
                timeline.get_by_role('button',name='Отправить',exact=True).click()
                expect(peer.locator('[data-rich-content]').filter(has_text='テスト').last).to_be_visible()
            finally:
                cdp.detach()
        # Independent thread composer and structural Enter in code block.
        rootrow=page.locator(f'[data-msg-id="{root}"]')
        message_action(page,rootrow,"Ответить в треде").click()
        panel=page.locator('section[aria-label="Треды"]')
        thread=page.locator('[data-composer="thread"]')
        tf=empty_field(thread,'Ответ в треде')
        tt=show_toolbar(thread)
        tt.get_by_role("button",name="Блок кода",exact=True).click()
        page.keyboard.insert_text("const a = 1;")
        tf.press("Enter")
        # PM intentionally processes iOS Enter through the DOM-change
        # fallback (up to 200ms). Wait for the actual newline, not a sleep.
        page.wait_for_function("(el)=>el.textContent==='const a = 1;\\n'",arg=tf.element_handle())
        page.keyboard.insert_text("@here")
        tf.press("Shift+Enter")
        page.wait_for_function("(el)=>el.textContent==='const a = 1;\\n@here\\n'",arg=tf.element_handle())
        page.keyboard.insert_text("next")
        page.wait_for_function("(el)=>el.textContent==='const a = 1;\\n@here\\nnext'",arg=tf.element_handle())
        assert tf.text_content()=="const a = 1;\n@here\nnext"
        expect(thread.get_by_role("button",name="Отправить",exact=True)).to_be_enabled()
        with page.expect_response("**/messages/rich") as replied:
            if mobile:
                thread.get_by_role("button",name="Отправить",exact=True).click()
            else:
                tf.press(modifier+"+Enter")
        assert replied.value.status in (200,201)
        assert replied.value.request.post_data_json["thread_root_id"]==root
        assert replied.value.json()["rich_content"]["blocks"]==[{"type":"code_block","text":"const a = 1;\n@here\nnext"}]
        assert not replied.value.json().get("group_mention")
        expect(panel.locator("pre code").filter(has_text="@here")).to_be_visible()
        # Real scope-aware EmojiPicker and clipboard image attachment in rich
        # thread; the timeline must neither stage it nor lose its own draft.
        tf.click()
        thread.get_by_role("button",name="Эмодзи",exact=True).click()
        picker=thread.locator("em-emoji-picker")
        picker.locator("input[type=search]").fill("rocket")
        picker.get_by_role("button",name="🚀",exact=True).first.click()
        expect(tf).to_have_text("🚀")
        tf.evaluate("""(el,encoded)=>{const bytes=Uint8Array.from(atob(encoded),c=>c.charCodeAt(0));
          const data=new DataTransfer();data.items.add(new File([bytes],'rich-thread.png',{type:'image/png'}));
          // Firefox deliberately removes injected DataTransfer from untrusted
          // ClipboardEvent; use the same event shape with explicit data for
          // deterministic application-level clipboard handling on all engines.
          const event=new ClipboardEvent('paste',{clipboardData:data,bubbles:true,cancelable:true});
          if(!event.clipboardData?.items.length)Object.defineProperty(event,'clipboardData',{value:data});
          el.dispatchEvent(event);}
        """,base64.b64encode(photo.getvalue()).decode())
        expect(thread.locator('form img[alt="rich-thread.png"]')).to_be_visible()
        expect(timeline.locator('form img[alt="rich-thread.png"]')).to_have_count(0)
        with page.expect_response("**/messages/rich") as attachment:
            thread.get_by_role("button",name="Отправить",exact=True).click()
        assert attachment.value.status in (200,201)
        assert attachment.value.request.post_data_json["media_id"]
        replyid=attachment.value.json()["id"]
        reply=panel.locator(f'[data-thread-message-id="{replyid}"]')
        expect(reply.locator("[data-rich-content]")).to_contain_text("🚀")
        if mobile:
            reply.get_by_role("button",name="Действия с сообщением",exact=True).click()
            page.get_by_role("dialog",name="Действия с сообщением",exact=True).get_by_role("button",name="Редактировать",exact=True).click()
        else:
            reply.get_by_role("button",name="Редактировать",exact=True).click()
        inline=reply.locator("[data-inline-editor]")
        inline_field=inline.locator(".ProseMirror")
        expect(inline_field).to_be_visible()
        inline_field.press(select_modifier+"+a")
        show_toolbar(inline).get_by_role("button",name="Жирный текст",exact=True).click()
        inline.get_by_role("button",name="Сохранить",exact=True).click()
        expect(reply.locator("[data-rich-content] strong")).to_have_text("🚀")
        expect(panel.locator("[data-thread-message-id]").filter(has_text="const a = 1;")).to_have_count(1)
        if result_dir := os.getenv("MESSENGER_QA_RESULTS"):
            page.screenshot(path=str(Path(result_dir)/f"rich-{engine}-{'mobile' if mobile else 'desktop'}-success.png"))
        panel.get_by_role("button",name="Закрыть треды").click()
        tools=show_toolbar(timeline)
        tools.get_by_role("button",name="Markdown",exact=True).click()
        expect(timeline.locator("textarea")).to_have_value("Markdown draft **literal**")
        # No destructive conversion on rich/Markdown mode return.
        if engine=='chromium' and not mobile:
            message_action(page,rootrow,"Ответить в треде").click()
            expect(tf).to_be_visible()
            stale_fallback(page,thread,thread=True)
            expect(timeline.locator('textarea')).to_have_value('Markdown draft **literal**')
            panel.get_by_role('button',name='Закрыть треды').click()
        if mobile:
            assert page.evaluate("document.documentElement.scrollWidth <= document.documentElement.clientWidth")
        assert not errors,errors
    except Exception:
        if result_dir := os.getenv("MESSENGER_QA_RESULTS"):
            page.screenshot(path=str(Path(result_dir)/f"rich-{engine}-{'mobile' if mobile else 'desktop'}-failure.png"))
        raise
    finally:
        page.close()
        peer.close()


def main():
    require_local_qa(os.environ)
    admin=call("/auth/login",json={"username":"admin","password":os.environ["ADMIN_PASSWORD"]})["access_token"]
    capabilities=call("/capabilities",admin,"GET")
    assert capabilities["rich_v1_write_enabled"] is True, "Run this gate with RICH_V1_WRITE_ENABLED on disposable stack"
    errors=[]
    try:
        with sync_playwright() as pw:
            profiles=[("chromium",False,None),("chromium",True,pw.devices['Pixel 7'])]
            if os.getenv("QA_RICH_MATRIX")=="1":
                profiles.extend([("firefox",False,None),("webkit",False,None),("webkit",True,pw.devices["iPhone 13"])])
            for engine,mobile,device in profiles:
                alice,a,_=account(admin)
                bob,b,bid=account(admin)
                cid=call("/chats/group",a,json={"name":"Rich editor QA","member_ids":[bid]})["id"]
                root=call(f"/chats/{cid}/messages",b,json={"content":"Rich root"})["id"]
                browser=getattr(pw,engine).launch(**({"executable_path":os.environ["CHROMIUM_PATH"]} if engine=="chromium" and os.getenv("CHROMIUM_PATH") else {}))
                label=engine+("-mobile" if mobile else "-desktop")
                print("=== Rich profile:",label,flush=True)
                try:
                    scenario(browser,alice,a,bob,b,cid,root,errors,mobile=mobile,device=device,engine=engine)
                    print("PASS rich",label,flush=True)
                finally:
                    browser.close()
                    call(f"/chats/{cid}",a,"DELETE")
        print("PASS: rich stored whitespace, literal paste, independent drafts, peer rendering, mark-only edit, thread code block")
    finally:
        cleanup_users()


if __name__=="__main__":
    main()
