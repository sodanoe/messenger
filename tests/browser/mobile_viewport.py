"""Mobile touch layouts: emulate keyboard resize/pan independently of layout viewport.

Desktop Chromium has no OS software keyboard. The visualViewport shim exercises
the exact browser resize/scroll event contract without claiming physical-device QA.
"""
import os

from playwright.sync_api import expect, sync_playwright

from tests.browser.support import message_action, WEB, account, api, call, cleanup_users, user_password, photo
from tests.browser.workspace_style import screenshot


VIEWPORT = """
(() => {
  const vv = new EventTarget();
  let height = null, top = 0, scale = 1;
  Object.defineProperties(vv, {
    height: {get: () => height ?? window.innerHeight},
    width: {get: () => window.innerWidth},
    offsetTop: {get: () => top},
    offsetLeft: {get: () => 0},
    scale: {get: () => scale},
  });
  Object.defineProperty(window, 'visualViewport', {configurable:true, value:vv});
  window.setKeyboardViewport = (next, offset=0, zoom=1) => {
    height = next; top = offset; scale = zoom;
    vv.dispatchEvent(new Event('resize'));
    vv.dispatchEvent(new Event('scroll'));
  };
})();
"""

PROFILES = (
    ("Android", 390, 844, "Mozilla/5.0 (Linux; Android 14; Pixel 7) AppleWebKit/537.36 Chrome/131.0 Mobile Safari/537.36"),
    ("iPhone", 320, 700, "Mozilla/5.0 (iPhone; CPU iPhone OS 18_0 like Mac OS X) AppleWebKit/605.1.15 Version/18.0 Mobile Safari/604.1"),
)


def keyboard(page, height, top):
    page.evaluate("([h,t]) => window.setKeyboardViewport(h,t)", [height, top])
    page.wait_for_function("""([h,t]) => {
        const r = document.querySelector('#root').getBoundingClientRect();
        return Math.abs(r.height-h)<1 && Math.abs(r.top-t)<1;
    }""", arg=[height, top])


def fitted(locator, top, height):
    expect(locator).to_be_visible()
    box = locator.bounding_box()
    assert box is not None, locator
    assert box["y"] >= top - 1 and box["y"] + box["height"] <= top+height+1, box


def swipe(target, x1, x2):
    target.evaluate("""(el,[x1,x2]) => {
      const touch=x=>new Touch({identifier:1,target:el,clientX:x,clientY:130});
      el.dispatchEvent(new TouchEvent('touchstart',{bubbles:true,touches:[touch(x1)],changedTouches:[touch(x1)]}));
      el.dispatchEvent(new TouchEvent('touchend',{bubbles:true,changedTouches:[touch(x2)]}));
    }""", [x1, x2])


def scenario(browser, username, root_id, image_id, errors, profile):
    name, width, height, ua = profile
    page = browser.new_page(viewport={"width":width,"height":height}, is_mobile=True, has_touch=True, device_scale_factor=2, user_agent=ua)
    page.set_default_timeout(12000)
    page.on("pageerror", lambda e: errors.append(str(e)))
    page.add_init_script(VIEWPORT)
    try:
        page.goto(WEB)
        page.get_by_placeholder("admin").fill(username)
        page.locator('input[type="password"]').fill(user_password)
        keyboard(page, 330, 0)
        page.get_by_text("Войти", exact=True).click()
        page.get_by_title("Профиль", exact=True).wait_for()
        keyboard(page, height, 0)
        page.locator("aside").get_by_text("Keyboard QA", exact=True).click()
        editor = page.locator(".chat-area textarea")
        expect(editor).to_be_visible()
        expect(editor).not_to_be_focused()
        assert page.get_by_text("Закрытая группа", exact=True).evaluate("el => el.scrollHeight <= el.clientHeight + 1")
        row = page.locator(f'[data-msg-id="{root_id}"]')
        expect(row.get_by_role("button", name="Действия с сообщением", exact=True)).to_be_visible()
        expect(row.get_by_title("Ответить", exact=True)).to_have_count(0)
        expect(row.get_by_title("Добавить реакцию", exact=True)).to_have_count(0)
        expect(page.get_by_role("button", name="Добавить в избранное", exact=True)).to_have_count(0)
        # One menu is present for media-only messages too, without unauthorized edit/delete.
        image_row = page.locator(f'[data-msg-id="{image_id}"]')
        image_row.get_by_role("button", name="Действия с сообщением", exact=True).tap()
        menu = page.get_by_role("dialog", name="Действия с сообщением", exact=True)
        expect(menu.get_by_role("button", name="Скопировать", exact=True)).to_have_count(0)
        expect(menu.get_by_role("button", name="Удалить", exact=True)).to_have_count(0)
        expect(menu.get_by_role("button", name="Ответить", exact=True)).to_be_visible()
        screenshot(page, f"mobile-sheet-{width}")
        menu.get_by_role("button", name="Закрыть меню", exact=True).tap()
        expect(menu).to_have_count(0)
        message_action(page, row, "Добавить реакцию").tap()
        page.get_by_role("group", name="Популярные реакции").get_by_role("button", name="👍", exact=True).tap()
        reaction = row.get_by_title("Снять реакцию 👍", exact=True)
        expect(reaction).to_be_visible()
        reaction.tap()
        expect(reaction).to_have_count(0)
        screenshot(page, f"mobile-clean-{width}")
        message_action(page, row, "Ответить").tap()
        expect(editor).to_be_focused()
        page.get_by_role("button", name="Отменить ответ", exact=True).tap()
        editor.tap()
        expect(editor).to_be_focused()
        shortened, offset = 390, (48 if name == "iPhone" else 0)
        keyboard(page, shortened, offset)
        # No layout viewport resize: this reproduces the reported failure.
        assert page.evaluate("window.innerHeight") == height
        fitted(editor, offset, shortened)
        send = page.locator(".chat-area").get_by_role("button", name="Отправить", exact=True)
        fitted(send, offset, shortened)
        assert send.bounding_box()["height"] >= 44
        editor.fill("Mobile line")
        editor.press("End")
        editor.press("Enter")
        expect(editor).to_have_value("Mobile line\n")
        page.locator(".chat-area").get_by_title("Эмодзи", exact=True).tap()
        expect(editor).not_to_be_focused()
        expect(page.get_by_text("+ Управление стикерами", exact=True)).to_be_visible()
        popover = page.get_by_text("+ Управление стикерами", exact=True).locator("xpath=../..")
        fitted(popover, offset, shortened)
        # Explicit close stays accessible even if the keyboard occupies half the screen.
        close_picker = page.get_by_role("button", name="Закрыть эмодзи", exact=True)
        fitted(close_picker, offset, shortened)
        close_picker.tap()
        expect(close_picker).to_have_count(0)
        keyboard(page, height, 0)
        editor = page.locator(".chat-area textarea")
        expect(editor).to_have_value("Mobile line\n")
        swipe(page.locator("[data-message-scroll]"), 150, 280)
        expect(editor).to_be_visible()
        swipe(page.locator(".chat-area"), 8, 120)
        expect(page.locator("aside").get_by_text("Keyboard QA", exact=True)).to_be_visible()
        page.locator("aside").get_by_text("Keyboard QA", exact=True).tap()
        expect(editor).not_to_be_focused()
        expect(editor).to_have_value("Mobile line\n")
        message_action(page, page.locator(f'[data-msg-id="{root_id}"]'), "Ответить в треде").tap()
        panel = page.get_by_role("region", name="Треды", exact=True)
        thread = panel.get_by_label("Ответ в треде")
        thread.tap()
        keyboard(page, shortened, offset)
        fitted(thread, offset, shortened)
        thread_send = panel.get_by_role("button", name="Отправить", exact=True)
        fitted(thread_send, offset, shortened)
        thread.fill("Thread mobile")
        thread.press("End")
        thread.press("Enter")
        expect(thread).to_have_value("Thread mobile\n")
        thread_send.tap()
        expect(panel.get_by_text("Thread mobile", exact=True).last).to_be_visible()
        own_reply = panel.locator("[data-thread-message-id]").filter(has_text="Thread mobile").last
        own_reply.get_by_role("button", name="Действия с сообщением", exact=True).tap()
        thread_menu = page.get_by_role("dialog", name="Действия с сообщением", exact=True)
        expect(thread_menu.get_by_role("button", name="Редактировать", exact=True)).to_be_visible()
        expect(thread_menu.get_by_role("button", name="Удалить", exact=True)).to_be_visible()
        expect(thread_menu.get_by_role("button", name="Добавить реакцию", exact=True)).to_be_visible()
        thread_menu.get_by_role("button", name="Закрыть меню", exact=True).tap()
        panel.get_by_role("button", name="Закрыть треды").tap()
        keyboard(page, height, 0)
        expect(editor).to_have_value("Mobile line\n")
        # A real viewport resize (orientation) follows the layout as well.
        page.set_viewport_size({"width":height,"height":width})
        page.evaluate("window.setKeyboardViewport(null,0)")
        page.wait_for_function("document.querySelector('#root').getBoundingClientRect().height === innerHeight")
        expect(editor).to_be_visible()
        assert not errors, errors
    finally:
        page.close()


def main():
    admin = call("/auth/login", json={"username":"admin","password":os.environ["ADMIN_PASSWORD"]})["access_token"]
    alice, a, _ = account(admin)
    _, b, bid = account(admin)
    cid = call("/chats/group", a, json={"name":"Keyboard QA","member_ids":[bid]})["id"]
    path = f"/chats/{cid}"
    for i in range(20):
        call(path+"/messages", b, json={"content":f"Keyboard history {i}"})
    image = call("/media/upload", b, files={"file":("mobile.png",photo.getvalue(),"image/png")})
    image_id = call(path+"/messages", b, json={"content":"","media_id":image["id"]})["id"]
    root = call(path+"/messages", b, json={"content":"Keyboard thread root"})["id"]
    errors = []
    try:
        with sync_playwright() as pw:
            browser = pw.chromium.launch(executable_path=os.getenv("CHROMIUM_PATH"))
            try:
                for profile in PROFILES:
                    scenario(browser, alice, root, image_id, errors, profile)
                    print(f"PASS: {profile[0]} touch, visual keyboard resize/pan, login, draft, emoji, edge navigation and thread")
            finally:
                browser.close()
    finally:
        api.delete(path, headers={"Authorization":"Bearer "+a})
        cleanup_users()


if __name__ == "__main__":
    main()
