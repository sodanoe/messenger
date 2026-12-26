"""Copy, authenticate, open older messages and replies without granting access."""
import os

from playwright.sync_api import expect, sync_playwright

from tests.browser.support import WEB, account, api, call, cleanup_users, sign_in, user_password


def login_link(browser, username, link, errors, mobile=False):
    page = browser.new_page(viewport={"width":390 if mobile else 1280,"height":800})
    page.set_default_timeout(12000)
    page.on("pageerror", lambda e: errors.append(str(e)))
    page.goto(link)
    page.get_by_placeholder("admin").fill(username)
    page.locator('input[type="password"]').fill(user_password)
    page.get_by_text("Войти", exact=True).click()
    page.get_by_title("Профиль", exact=True).wait_for(state="attached")
    return page


def main():
    admin = call("/auth/login", json={"username":"admin","password":os.environ["ADMIN_PASSWORD"]})["access_token"]
    alice, a, _ = account(admin)
    bob, _, bid = account(admin)
    outsider, _, _ = account(admin)
    cid = call("/chats/group", a, json={"name":"Permalink QA","member_ids":[bid]})["id"]
    path = f"/chats/{cid}"
    root = call(path+"/messages", a, json={"content":"Old linked root"})["id"]
    reply = call(path+"/messages", a, json={"content":"Linked thread reply","thread_root_id":root})["id"]
    errors = []
    try:
        with sync_playwright() as pw:
            browser = pw.chromium.launch(executable_path=os.getenv("CHROMIUM_PATH"))
            try:
                first = sign_in(browser, alice, errors)
                first.context.grant_permissions(["clipboard-read", "clipboard-write"])
                first.locator("aside").get_by_text("Permalink QA", exact=True).click()
                row = first.locator(f'[data-msg-id="{root}"]')
                row.hover()
                row.get_by_role("button", name="Действия с сообщением", exact=True).click()
                first.get_by_role("button", name="Скопировать ссылку", exact=True).click()
                expect(first.get_by_text("Ссылка скопирована", exact=True)).to_be_visible()
                root_link = first.evaluate("navigator.clipboard.readText()")
                assert root_link == WEB.rstrip("/") + f"/#message/{cid}/{root}"
                row.hover()
                row.get_by_title("Ответить в треде", exact=True).click()
                thread = first.locator(f'[data-thread-message-id="{reply}"]')
                thread.get_by_role("button", name="Действия с сообщением", exact=True).click()
                first.get_by_role("dialog", name="Действия с сообщением", exact=True).get_by_role("button", name="Скопировать ссылку", exact=True).click()
                thread_link = WEB.rstrip("/") + f"/#message/{cid}/{reply}"
                first.wait_for_function("link => navigator.clipboard.readText().then(x=>x===link)", arg=thread_link)
                first.close()

                # Target is older than the initial page; opening must load real history.
                for i in range(55):
                    call(path+"/messages", a, json={"content":f"Newer than permalink {i}"})
                second = login_link(browser, bob, root_link, errors)
                expect(second.locator(f'[data-msg-id="{root}"]')).to_be_visible(timeout=20000)
                assert second.evaluate("location.hash") == ""
                second.evaluate("(hash) => location.hash = hash", f"message/{cid}/{reply}")
                panel = second.get_by_role("region", name="Треды", exact=True)
                expect(panel.locator(f'[data-thread-message-id="{reply}"]')).to_be_visible(timeout=20000)
                second.set_viewport_size({"width":390,"height":800})
                second.context.grant_permissions(["clipboard-read", "clipboard-write"])
                panel.locator(f'[data-thread-message-id="{reply}"]').get_by_role("button", name="Действия с сообщением", exact=True).click()
                second.get_by_role("dialog", name="Действия с сообщением", exact=True).get_by_role("button", name="Скопировать ссылку", exact=True).click()
                second.wait_for_function("link => navigator.clipboard.readText().then(x=>x===link)", arg=thread_link)
                second.close()

                # Opening a link is not joining a private conversation.
                stranger = login_link(browser, outsider, thread_link, errors, mobile=True)
                expect(stranger.get_by_text("Сообщение недоступно", exact=True)).to_be_visible()
                expect(stranger.locator("aside").get_by_text("Permalink QA", exact=True)).to_have_count(0)
                expect(stranger.locator(f'[data-thread-message-id="{reply}"]')).to_have_count(0)
                stranger.close()

                api.delete(path+f"/messages/{root}", headers={"Authorization":"Bearer "+a}).raise_for_status()
                phone = login_link(browser, bob, thread_link, errors, mobile=True)
                expect(phone.get_by_text("Исходное сообщение удалено", exact=True)).to_be_visible(timeout=15000)
                expect(phone.locator(f'[data-thread-message-id="{reply}"]')).to_be_visible()
                phone.get_by_role("button", name="Закрыть треды", exact=True).click()
                phone.evaluate("(hash) => location.hash = hash", f"message/{cid}/{root}")
                expect(phone.get_by_text("Сообщение недоступно", exact=True)).to_be_visible()
                assert not errors, errors
                print("PASS: copy desktop/mobile, login with link, old timeline, thread anchor, deleted/unauthorized link")
            finally:
                browser.close()
    finally:
        api.delete(path, headers={"Authorization":"Bearer "+a})
        cleanup_users()


if __name__ == "__main__":
    main()
