"""Both composers share actual controls without sharing drafts, media or reply routing."""
import base64
import os
from pathlib import Path

from playwright.sync_api import expect, sync_playwright

from tests.browser.support import account, api, call, cleanup_users, message_action, photo, sign_in


def geometry(box):
    return box.locator('[data-composer-row]').evaluate("""row => {
      const field = row.querySelector('textarea');
      const buttons = [...row.querySelectorAll('button')].map(button => {
        const rect=button.getBoundingClientRect();
        return [button.getAttribute('aria-label'),rect.width,rect.height,getComputedStyle(button).borderRadius];
      });
      return {buttons,font:getComputedStyle(field).fontSize,line:getComputedStyle(field).lineHeight,
        radius:getComputedStyle(row).borderRadius, textareaHeight:field.getBoundingClientRect().height};
    }""")


def screenshot(page, name):
    directory = os.getenv("QA_STYLE_SCREENSHOTS")
    if directory:
        Path(directory).mkdir(parents=True, exist_ok=True)
        page.screenshot(path=str(Path(directory) / (name + ".png")))


def main():
    admin = call("/auth/login", json={"username":"admin","password":os.environ["ADMIN_PASSWORD"]})["access_token"]
    alice, a, _ = account(admin)
    _, b, bid = account(admin)
    cid = call("/chats/group", a, json={"name":"Shared composer QA","member_ids":[bid]})["id"]
    path = f"/chats/{cid}"
    root = call(path+"/messages", b, json={"content":"Shared editor root"})["id"]
    errors = []
    try:
        with sync_playwright() as pw:
            browser = pw.chromium.launch(executable_path=os.getenv("CHROMIUM_PATH"))
            try:
                page = sign_in(browser, alice, errors)
                page.locator("aside").get_by_text("Shared composer QA", exact=True).click()
                timeline = page.locator('[data-composer="timeline"]')
                main_input = timeline.locator("textarea")
                main_input.fill("Main draft remains separate")
                base = geometry(timeline)
                row = page.locator(f'[data-msg-id="{root}"]')
                row.hover()
                row.get_by_title("Ответить в треде").click()
                panel = page.get_by_role("region", name="Треды")
                thread = panel.locator('[data-composer="thread"]')
                thread_input = thread.get_by_label("Ответ в треде")
                expect(thread_input).to_be_visible()
                assert geometry(thread) == base, (geometry(thread), base)
                thread.get_by_role("button", name="Эмодзи", exact=True).click()
                picker = thread.locator("em-emoji-picker")
                picker.locator("input[type=search]").fill("rocket")
                picker.get_by_role("button", name="🚀", exact=True).first.click()
                expect(thread_input).to_have_value("🚀")
                expect(main_input).to_have_value("Main draft remains separate")
                thread_input.fill("Thread pasted photo")
                thread_input.evaluate("""(input, encoded) => {
                    const bytes=Uint8Array.from(atob(encoded), c=>c.charCodeAt(0));
                    const data=new DataTransfer();
                    data.items.add(new File([bytes], 'thread-paste.png',{type:'image/png'}));
                    input.dispatchEvent(new ClipboardEvent('paste',{clipboardData:data,bubbles:true,cancelable:true}));
                }""", base64.b64encode(photo.getvalue()).decode())
                expect(thread.locator("form img")).to_be_visible()
                expect(timeline.locator("form img")).to_have_count(0)
                # A text edit made before the first send's HTTP response is preserved.
                pattern=f"**/chats/{cid}/messages"
                def reply_after_edit(route):
                    if route.request.method != "POST":
                        route.continue_()
                        return
                    assert route.request.post_data_json["thread_root_id"] == root
                    response = route.fetch()
                    assert response.ok
                    thread_input.fill("Next thread draft")
                    route.fulfill(response=response)
                page.route(pattern, reply_after_edit)
                thread.get_by_role("button", name="Отправить", exact=True).click()
                expect(panel.get_by_text("Thread pasted photo", exact=True)).to_be_visible()
                expect(thread_input).to_have_value("Next thread draft")
                expect(thread.locator("form img")).to_have_count(0)
                expect(main_input).to_have_value("Main draft remains separate")
                assert not page.locator("[data-message-scroll]").get_by_text("Thread pasted photo",exact=True).count()
                page.unroute(pattern)
                thread_input.press("Enter")
                expect(panel.get_by_text("Next thread draft", exact=True)).to_be_visible()
                expect(thread_input).to_have_value("")
                screenshot(page,"composer-desktop")
                panel.get_by_role("button",name="Закрыть треды").click()
                for width in (320,390):
                    page.set_viewport_size({"width":width,"height":844})
                    main_input.fill("x")
                    main_geometry = geometry(timeline)
                    message_action(page,row,"Ответить в треде").click()
                    expect(thread_input).to_be_visible()
                    thread_input.fill("x")
                    assert geometry(thread) == main_geometry, (geometry(thread),main_geometry)
                    for control in thread.locator('[data-composer-row] button').all():
                        rect = control.bounding_box()
                        assert rect and rect["height"] >= 44 and rect["x"] >= 0 and rect["x"]+rect["width"] <= width+1,rect
                    thread_input.press("End")
                    thread_input.press("Shift+Enter")
                    expect(thread_input).to_have_value("x\n")
                    assert page.evaluate("document.documentElement.scrollWidth <= document.documentElement.clientWidth")
                    screenshot(page,"composer-mobile-"+str(width))
                    panel.get_by_role("button",name="Закрыть треды").click()
                    expect(main_input).to_have_value("x")
                assert not errors,errors
                print("PASS: common real composer geometry and controls, thread emoji and pasted attachment isolation, in-flight draft preservation, 320/390 px")
            finally:
                browser.close()
    finally:
        api.delete(path, headers={"Authorization":"Bearer "+a})
        cleanup_users()


if __name__ == "__main__":
    main()
