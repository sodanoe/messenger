"""Full emoji picker shared by composer, timeline and mobile thread."""
import os
from uuid import uuid4

from playwright.sync_api import expect, sync_playwright

from tests.browser.support import account, call, cleanup_users, message_action, photo, sign_in


def main():
    admin = call("/auth/login", json={"username":"admin","password":os.environ["ADMIN_PASSWORD"]})["access_token"]
    alice, a, _ = account(admin)
    bob, b, bid = account(admin)
    cid = call("/chats/group", a, json={"name":"Reaction picker QA","member_ids":[bid]})["id"]
    path = f"/chats/{cid}"
    root = call(path + "/messages", a, json={"content":"Reaction root"})["id"]
    reply = call(path + "/messages", a, json={"content":"Reaction thread reply","thread_root_id":root})["id"]
    shortcode = "reactqa_" + uuid4().hex[:8]
    sticker = call("/emojis/", a, data={"shortcode":shortcode}, files={"file":("reaction.png",photo.getvalue(),"image/png")})
    errors = []
    try:
        with sync_playwright() as pw:
            browser = pw.chromium.launch(executable_path=os.getenv("CHROMIUM_PATH"))
            try:
                page = sign_in(browser, bob, errors)
                page.locator("aside").get_by_text("Reaction picker QA",exact=True).click()
                row = page.locator(f'[data-msg-id="{root}"]')
                dialog = page.get_by_role("dialog",name="Выбрать реакцию",exact=True)
                grid = dialog.locator("em-emoji-picker")
                search = grid.locator("input[type=search]")

                def open_picker(target):
                    message_action(page,target,"Добавить реакцию").click()
                    expect(dialog).to_be_visible()
                    expect(search).to_be_visible()

                def choose(name, value, target):
                    search.fill(name)
                    grid.get_by_role("button",name=value,exact=True).first.click()
                    expect(dialog).to_have_count(0)
                    reaction = target.get_by_title("Снять реакцию " + value,exact=True)
                    expect(reaction).to_be_visible()
                    reaction.click()
                    expect(reaction).to_have_count(0)

                open_picker(row)
                assert dialog.bounding_box()["height"] > 200
                if os.getenv("QA_REACTION_DESKTOP"):
                    page.screenshot(path=os.environ["QA_REACTION_DESKTOP"])
                choose("fire","🔥",row)

                open_picker(row)
                search.fill(shortcode)
                grid.get_by_title(shortcode,exact=True).first.click()
                custom = row.get_by_title(f"Снять реакцию :{shortcode}:",exact=True)
                expect(custom).to_be_visible()
                custom.click()
                expect(custom).to_have_count(0)

                open_picker(row)
                page.keyboard.press("Escape")
                expect(dialog).to_have_count(0)

                # Message composer uses the same component and full catalog.
                page.get_by_title("Эмодзи",exact=True).click()
                composer = page.locator("em-emoji-picker")
                composer.locator("input[type=search]").fill("rocket")
                composer.get_by_role("button",name="🚀",exact=True).first.click()
                editor = page.locator(".chat-area textarea").first
                expect(editor).to_have_value("🚀")
                editor.fill("")

                row.hover()
                row.get_by_title("Ответить в треде",exact=True).click()
                thread = page.locator(f'[data-thread-message-id="{reply}"]')
                expect(thread).to_be_visible()
                page.set_viewport_size({"width":390,"height":780})
                open_picker(thread)
                box = dialog.bounding_box()
                assert box["x"] >= 0 and box["x"] + box["width"] <= 390 and box["y"] + box["height"] <= 780
                if os.getenv("QA_REACTION_MOBILE"):
                    page.screenshot(path=os.environ["QA_REACTION_MOBILE"])
                choose("party popper","🎉",thread)
                assert not errors, errors
                page.close()

                # Simulate the cached app losing one optional asset.
                failure_errors = []
                page = sign_in(browser, alice, failure_errors)
                blocked = []
                def fail(route):
                    blocked.append(route.request.url)
                    route.abort()
                page.route("**/assets/native-*.js", fail)
                page.locator("aside").get_by_text("Reaction picker QA",exact=True).click()
                page.locator(f'[data-msg-id="{root}"]').hover()
                page.locator(f'[data-msg-id="{root}"]').get_by_title("Добавить реакцию",exact=True).click()
                panel = page.get_by_role("dialog",name="Выбрать реакцию",exact=True)
                expect(panel.get_by_text("Не удалось загрузить эмодзи",exact=True)).to_be_visible()
                assert blocked
                panel.get_by_role("button",name=f":{shortcode}:",exact=True).click()
                expect(page.locator(f'[data-msg-id="{root}"]').get_by_title(f"Снять реакцию :{shortcode}:",exact=True)).to_be_visible()
                print("PASS: real full emoji search, custom, composer, mobile thread, removal, keyboard escape and failed-chunk fallback")
            finally:
                browser.close()
    finally:
        call(f"/emojis/{sticker['id']}",a,"DELETE")
        call(path,a,"DELETE")
        cleanup_users()


if __name__ == "__main__":
    main()
