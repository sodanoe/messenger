"""Cross-engine real-app smoke and axe findings, disposable stack only."""
import json
import os
from pathlib import Path
import shutil

from playwright.sync_api import expect, sync_playwright

from tests.local.guard import require_local_qa

require_local_qa(os.environ)
from tests.browser.support import WEB, account, call, cleanup_users, user_password  # noqa: E402


def main():
    admin=call('/auth/login',json={'username':'admin','password':os.environ['ADMIN_PASSWORD']})['access_token']
    alice,a,_=account(admin)
    bob,b,bid=account(admin)
    cid=call('/chats/group',a,json={'name':'Cross browser QA','member_ids':[bid]})['id']
    path=f'/chats/{cid}'
    root=call(path+'/messages',b,json={'content':'Cross-engine initial message'})['id']
    report=[]
    results=Path(os.environ["MESSENGER_QA_RESULTS"])
    axe=Path.home()/'.cache/messenger-local-qa/npm/node_modules/axe-core/axe.min.js'
    if not axe.is_file():
        raise RuntimeError("Install pinned local axe-core to run browser-matrix")
    try:
        with sync_playwright() as pw:
            for name,mobile in (("chromium",False),("firefox",False),("webkit",False),("webkit",True)):
                engine=getattr(pw,name)
                options={}
                if name=="chromium" and shutil.which("google-chrome"):
                    options["executable_path"]=shutil.which("google-chrome")
                browser=engine.launch(**options)
                try:
                    context=browser.new_context(**(pw.devices['iPhone 13'] if mobile else
                                                     {'viewport':{'width':1280,'height':800}}))
                    page=context.new_page()
                    page.set_default_timeout(12000)
                    errors=[]
                    page.on('pageerror',lambda error: errors.append(str(error)))
                    page.add_init_script(path=str(axe))
                    page.goto(WEB)
                    page.get_by_placeholder("admin").fill(alice)
                    page.locator('input[type="password"]').fill(user_password)
                    page.get_by_text("Войти",exact=True).click()
                    page.get_by_title('Профиль',exact=True).wait_for()
                    page.locator('aside').get_by_text('Cross browser QA',exact=True).click()
                    expect(page.locator(f'[data-msg-id="{root}"]')).to_be_visible()
                    text=f'{name} {"mobile" if mobile else "desktop"} send'
                    editor=page.locator('.chat-area textarea')
                    editor.fill(text)
                    if mobile:
                        page.get_by_role('button',name='Отправить',exact=True).click()
                    else:
                        editor.press('Enter')
                    expect(page.get_by_text(text,exact=True)).to_be_visible()
                    assert any(m["content"]==text for m in call(path+'/messages?mark_read=false',a,'GET')['messages'])
                    findings=page.evaluate("""async () => {
                        const result=await axe.run();
                        return result.violations.map(v=>({id:v.id,impact:v.impact,description:v.description,
                            nodes:v.nodes.map(n=>({target:n.target,failureSummary:n.failureSummary}))}));
                    }""")
                    report.append({"engine":name,"mobile":mobile,"violations":findings})
                    (results/"axe.json").write_text(json.dumps(report,indent=2,ensure_ascii=False))
                    assert not errors,errors
                    print(f"PASS: {name} {'mobile' if mobile else 'desktop'}; axe {len(findings)} rule findings")
                finally:
                    browser.close()
    finally:
        call(path,a,'DELETE')
        cleanup_users()


if __name__=="__main__":
    main()
