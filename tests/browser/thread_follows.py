"""Follow a root, see cross-device inbox updates, unfollow, and navigate on mobile."""
import os

from playwright.sync_api import expect, sync_playwright

from tests.browser.support import account, api, call, cleanup_users, sign_in


def main():
    admin = call("/auth/login", json={"username":"admin","password":os.environ["ADMIN_PASSWORD"]})["access_token"]
    alice, a, _ = account(admin)
    bob, b, bid = account(admin)
    cid = call("/chats/group", a, json={"name":"Follow UI QA","member_ids":[bid]})["id"]
    path = f"/chats/{cid}"
    root = call(path + "/messages", a, json={"content":"Follow this root"})["id"]
    errors = []
    try:
        with sync_playwright() as pw:
            browser = pw.chromium.launch(executable_path=os.getenv("CHROMIUM_PATH"))
            try:
                first, second, peer = sign_in(browser, alice, errors), sign_in(browser, alice, errors), sign_in(browser, bob, errors)
                for page in (first, second):
                    page.locator("aside").get_by_text("Follow UI QA", exact=True).click()
                    row = page.locator(f'[data-msg-id="{root}"]')
                    row.hover()
                    row.get_by_title("Ответить в треде").click()
                    expect(page.get_by_role("button", name="Подписаться на тред")).to_be_visible()
                first.get_by_role("button", name="Подписаться на тред").click()
                expect(second.get_by_role("button", name="Отписаться от треда")).to_be_visible()
                second.get_by_role("button", name="Закрыть треды").click()
                first.get_by_role("button", name="Закрыть треды").click()
                first.get_by_role("button", name="Мои треды", exact=True).click()
                inbox = first.get_by_role("region", name="Мои треды")
                expect(inbox.get_by_text("Follow this root", exact=True)).to_be_visible()
                peer.get_by_role("button", name="Мои треды", exact=True).click()
                expect(peer.get_by_text("Подписок на треды пока нет", exact=True)).to_be_visible()
                reply = call(path + "/messages", b, json={"content":"Fresh followed reply","thread_root_id":root})["id"]
                expect(inbox.get_by_text("Fresh followed reply", exact=True)).to_be_visible()
                expect(inbox.locator("[data-thread-unread]")).to_have_attribute("data-thread-unread", "1")
                # Reply author is automatically subscribed; other members
                # cannot access a peer's private subscription before replying.
                expect(peer.get_by_role("region", name="Мои треды").get_by_text("Fresh followed reply", exact=True)).to_be_visible()
                # This page represents the visible reader, not the background peer.
                first.bring_to_front()
                with first.expect_response(lambda response: response.request.method == "POST"
                                           and response.url.endswith(f"/chats/{cid}/threads/{root}/read")) as received:
                    inbox.get_by_role("button").filter(has_text="Fresh followed reply").click()
                    expect(first.locator(f'[data-thread-message-id="{reply}"]')).to_be_visible()
                # Wait for the actual debounced read receipt instead of sleeping 500ms.
                assert received.value.ok and received.value.json()["read_through"] >= reply
                assert call("/threads/following", a, "GET")["threads"][0]["unread_count"] == 0
                first.get_by_role("button", name="Закрыть треды").click()
                first.get_by_role("button", name="Мои треды", exact=True).click()
                first.set_viewport_size({"width":390,"height":780})
                first.locator(".chat-area").get_by_role("button", name="Назад к чатам", exact=True).click()
                expect(inbox.get_by_text("Fresh followed reply", exact=True)).to_be_visible()
                inbox.get_by_role("button").filter(has_text="Fresh followed reply").click()
                expect(first.locator(f'[data-thread-message-id="{reply}"]')).to_be_visible()
                first.get_by_role("button", name="Закрыть треды").click()
                first.locator(".chat-area").get_by_role("button", name="Назад к чатам", exact=True).click()
                first.get_by_role("button", name="Мои треды", exact=True).click()
                second.locator(f'[data-msg-id="{root}"]').hover()
                second.locator(f'[data-msg-id="{root}"]').get_by_title("Ответить в треде").click()
                second.get_by_role("button", name="Отписаться от треда").click()
                expect(inbox.get_by_text("Подписок на треды пока нет", exact=True)).to_be_visible()
                assert not errors, errors
                print("PASS: follow root before replies, live cross-device inbox, private subscription and navigation")
            finally:
                browser.close()
    finally:
        api.delete(path, headers={"Authorization":"Bearer "+a})
        cleanup_users()


if __name__ == "__main__":
    main()
