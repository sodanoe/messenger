"""A new user selection must win over the editor's previous action."""
import os
import re

from playwright.sync_api import expect, sync_playwright
from tests.browser.composer_formatting import show_toolbar
from tests.browser.support import account, call, cleanup_users, sign_in
from tests.browser.visual_composer import toggle

SCOPE='[data-composer="thread"]'


def select_after_action(button, visual):
    # Reproduce the actual event ordering deterministically. An action commits
    # a draft change; the user selects its entire new value before the next
    # paint (e.g. select-all then replace). A stale RAF from the earlier action
    # must not overwrite this newer selection.
    return button.evaluate("""(button,visual)=>{
      const field=document.querySelector('[data-composer="thread"] '+(visual?'.cm-content':'textarea'));
      button.click();
      field.focus();
      if(visual)field.dispatchEvent(new KeyboardEvent('keydown',{key:'a',ctrlKey:true,bubbles:true,cancelable:true}));
      else field.setSelectionRange(0,field.value.length);
      return new Promise(resolve=>requestAnimationFrame(()=>resolve(visual
        ? window.getSelection().toString()
        : {value:field.value,start:field.selectionStart,end:field.selectionEnd})));
    }""",visual)


def assert_all(result,value,visual):
    if visual:
        assert result.replace('\u00a0',' ')==value,result
    else:
        expected={'value':value,'start':0,'end':len(value.encode('utf-16-le'))//2}
        assert result==expected,(result,expected)


def edit_value(page,field,text,visual):
    if visual:
        field.click()
        field.press('Control+a')
        field.press('Backspace')
        if text:
            page.keyboard.insert_text(text)
    else:
        field.fill(text)


def run_action(page,thread,bob,kind,visual):
    field=thread.locator('.cm-content' if visual else 'textarea')
    tools=show_toolbar(thread)
    if kind=='mention':
        edit_value(page,field,'@ch',visual)
        channel=thread.get_by_role('option',name=re.compile('@channel'))
        expect(channel).to_be_visible()
        result=select_after_action(channel,visual)
        assert_all(result,'@channel ',visual)
        # A newer selection replaces the entire previous group mention. The
        # subsequent real member selection must not append to @channel.
        page.keyboard.insert_text('@'+bob[:6])
        member=thread.get_by_role('option',name=re.compile(re.escape(bob)))
        expect(member).to_be_visible()
        member.click()
        if visual:
            field=toggle(thread,False)
        expect(field).to_have_value('@'+bob+' ')
        assert field.evaluate('el=>el.selectionStart===el.value.length&&el.selectionEnd===el.value.length')
        # A stale suggestion must never edit at a caret which has already
        # moved away from its original mention query.
        if visual:
            field=toggle(thread,True)
            edit_value(page,field,'@ch',True)
            expect(channel).to_be_visible()
            field.press('Home')
            channel.click()
            field=toggle(thread,False)
        else:
            field.fill('@ch')
            expect(channel).to_be_visible()
            field.evaluate('el=>el.setSelectionRange(0,0)')
            channel.click()
        expect(field).to_have_value('@ch')
        assert field.evaluate('el=>el.selectionStart===0&&el.selectionEnd===0')
    elif kind=='format':
        edit_value(page,field,'Format selection',visual)
        if visual:
            field.press('Control+a')
        else:
            field.evaluate('el=>el.setSelectionRange(0,el.value.length)')
        result=select_after_action(tools.get_by_role('button',name='Жирный текст',exact=True),visual)
        # The entire visual selection and the styled label look identical,
        # but their source ranges differ. Replacing the complete selection
        # must discard the paired markers rather than retaining bold.
        assert_all(result,'Format selection' if visual else '**Format selection**',visual)
        page.keyboard.insert_text('replacement')
        if visual:
            field=toggle(thread,False)
        expect(field).to_have_value('replacement')
    else:
        edit_value(page,field,'',visual)
        thread.get_by_role('button',name='Эмодзи',exact=True).click()
        picker=thread.locator('em-emoji-picker')
        picker.locator('input[type=search]').fill('rocket')
        result=select_after_action(picker.get_by_role('button',name='🚀',exact=True).first,visual)
        assert_all(result,'🚀',visual)
        page.keyboard.insert_text('replacement')
        if visual:
            field=toggle(thread,False)
        expect(field).to_have_value('replacement')
    field.fill('')
    print(f'PASS: {kind} {"visual" if visual else "source"} preserves newer selection and draft',flush=True)


def main():
    admin=call('/auth/login',json={'username':'admin','password':os.environ['ADMIN_PASSWORD']})['access_token']
    alice,a,_=account(admin)
    bob,b,bid=account(admin)
    cid=call('/chats/group',a,json={'name':'Caret race QA','member_ids':[bid]})['id']
    root=call(f'/chats/{cid}/messages',b,json={'content':'Caret root'})['id']
    errors=[]
    try:
        with sync_playwright() as pw:
            browser=pw.chromium.launch(executable_path=os.getenv('CHROMIUM_PATH'))
            try:
                page=sign_in(browser,alice,errors)
                page.locator('aside').get_by_text('Caret race QA',exact=True).click()
                row=page.locator(f'[data-msg-id="{root}"]')
                row.hover()
                row.get_by_title('Ответить в треде').click()
                thread=page.locator(SCOPE)
                for visual in (False,True):
                    for kind in ('mention','format','emoji'):
                        only=os.getenv('QA_CARET_CASE')
                        if only and only!=f'{kind}-{"visual" if visual else "source"}':
                            continue
                        if visual:
                            toggle(thread,True)
                        run_action(page,thread,bob,kind,visual)
                assert not errors,errors
            finally:
                browser.close()
    finally:
        call(f'/chats/{cid}',a,'DELETE')
        cleanup_users()


if __name__=='__main__':
    main()
