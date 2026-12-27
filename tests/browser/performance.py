"""Measure lazy gallery requests and scoped thread reloads on a disposable stack."""
import os

from playwright.sync_api import expect, sync_playwright

from tests.browser.support import chat_action, sign_in
from tests.browser.support import account, api, call, photo, users


def exercise(browser, alice, a, b, bid):
    errors = []
    group = call("/chats/group",a,json={"name":"Performance QA","member_ids":[bid]})["id"]
    path = f"/chats/{group}"
    files = set()
    try:
        # Distinct uploads, not 100 references to the same cached Blob.
        for i in range(100):
            media = call("/media/upload",b,files={"file":(f"photo-{i}.png",photo.getvalue(),"image/png")})
            files.add("/api/v1"+media["url"])
            call(path+"/messages",b,json={"content":str(i),"media_id":media["id"]})
        root = call(path+"/messages",b,json={"content":"Active thread"})["id"]
        other = call(path+"/messages",b,json={"content":"Other thread"})["id"]
        call(path+"/messages",b,json={"content":"First reply","thread_root_id":root})
        page=sign_in(browser,alice,errors)
        page.locator("aside").get_by_text("Performance QA",exact=True).click()
        expect(page.locator(f'[data-msg-id="{root}"]')).to_be_visible()
        page.wait_for_timeout(800)
        requested = set()
        thread_requests = []
        from urllib.parse import urlparse
        def track(request):
            target = urlparse(request.url).path
            if target in files:
                requested.add(target)
            if target.endswith(f"/threads/{root}/messages"):
                thread_requests.append(target)
        page.on("request",track)
        chat_action(page, "Профиль группы").click()
        cells=page.get_by_label("Открыть фото")
        expect(cells).to_have_count(100)
        page.wait_for_timeout(1300)
        first_count=len(requested)
        print(f"Gallery initial unique image requests: {first_count}",flush=True)
        # A visible image already acquired by the timeline may need zero
        # additional requests. Verify actual rendering, then scroll to a
        # distinct older image outside the initial cache/viewport.
        expect(cells.first.locator("img")).to_be_visible(timeout=10000)
        first_count = len(requested)
        assert 0 <= first_count < 40, first_count
        panel=page.get_by_title("Закрыть (Esc)").locator("..")
        panel.evaluate("el=>el.scrollTop=el.scrollHeight")
        expect(cells.last.locator("img")).to_be_visible(timeout=10000)
        assert first_count < len(requested) < 70, (first_count, len(requested))
        page.get_by_title("Закрыть (Esc)").click()
        page.locator(f'[data-msg-id="{root}"]').hover()
        page.locator(f'[data-msg-id="{root}"]').get_by_title("Ответить в треде").click()
        thread=page.locator('section[aria-label="Треды"]')
        expect(thread.get_by_text("First reply",exact=True)).to_be_visible()
        page.wait_for_timeout(350)
        before=len(thread_requests)
        call(path+"/messages",b,json={"content":"Unrelated timeline"})
        page.wait_for_timeout(600)
        call(path+"/messages",b,json={"content":"Unrelated thread reply","thread_root_id":other})
        page.wait_for_timeout(600)
        unrelated=len(thread_requests)-before
        print(f"Thread reloads from two unrelated messages: {unrelated}",flush=True)
        assert unrelated==0, unrelated
        call(path+"/messages",b,json={"content":"Relevant reply","thread_root_id":root})
        expect(thread.get_by_text("Relevant reply",exact=True)).to_be_visible()
        assert len(thread_requests)>before
        assert not errors, errors
        page.close()
        print("PASS: lazy gallery and scoped thread invalidation")
    finally:
        call(path,a,"DELETE")


def main():
    admin=call("/auth/login",json={"username":"admin","password":os.environ["ADMIN_PASSWORD"]})["access_token"]
    alice,a,_=account(admin)
    _,b,bid=account(admin)
    try:
        with sync_playwright() as pw:
            browser=pw.chromium.launch(executable_path=os.getenv("CHROMIUM_PATH"))
            try:
                exercise(browser,alice,a,b,bid)
            finally:
                browser.close()
    finally:
        for token in users:
            api.delete("/users/me",headers={"Authorization":"Bearer "+token})
        api.close()


if __name__=="__main__":
    main()
