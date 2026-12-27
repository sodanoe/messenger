"""Rich response-budget pages that fit a phone viewport must preload automatically."""

import os
from urllib.parse import parse_qs, urlparse
from uuid import uuid4

from playwright.sync_api import expect, sync_playwright

from tests.browser.history_scroll_media import login, native_up, sample, settle
from tests.browser.support import (
    account,
    assert_bounded_history_window,
    call,
    cleanup_users,
)
from tests.local.guard import require_local_qa


def main():
    require_local_qa(os.environ)
    admin = call(
        "/auth/login",
        json={"username": "admin", "password": os.environ["ADMIN_PASSWORD"]},
    )["access_token"]
    assert call("/capabilities", admin, "GET")["rich_v1_write_enabled"] is True
    user, a, _ = account(admin)
    _, _, bid = account(admin)
    cid = call(
        "/chats/group", a, json={"name": "Rich short page QA", "member_ids": [bid]}
    )["id"]
    path = f"/chats/{cid}"
    try:
        # Own history avoids a separate legitimate offline incoming replay
        # racing the first HTTP page. The real WS remains connected.
        for i in range(25):
            call(
                path + "/messages/rich",
                a,
                json={
                    "content_format": "rich-v1",
                    "client_id": str(uuid4()),
                    "rich_content": {
                        "blocks": [
                            {
                                "type": "paragraph",
                                "runs": [{"text": f"rich-{i:02d}", "marks": []}],
                            }
                        ]
                    },
                },
            )
        # Same actual authorized server route the browser will use, not a
        # fabricated smaller response. Rich payload budget limits this page.
        initial = call(path + "/messages?scope=timeline&mark_read=false", a, "GET")
        count = len(initial["messages"])
        assert 0 < count <= 8 and initial["next_cursor"] is not None, initial
        with sync_playwright() as pw:
            browser = pw.chromium.launch(executable_path=os.getenv("CHROMIUM_PATH"))
            try:
                page = browser.new_page(
                    **{
                        **pw.devices["Pixel 7"],
                        "viewport": {"width": 320, "height": 640},
                    }
                )
                errors = []
                page.on("pageerror", lambda e: errors.append(str(e)))
                cursors = []
                held = []

                def intercept(route):
                    cursor = parse_qs(urlparse(route.request.url).query).get("cursor")
                    if not cursor:
                        route.continue_()
                        return
                    cursors.append(int(cursor[0]))
                    if len(cursors) == 1:
                        held.append(route)
                    else:
                        route.continue_()

                page.route(f"**/chats/{cid}/messages?*", intercept)
                login(page, user)
                with page.expect_request(
                    lambda r: (
                        urlparse(r.url).path.endswith(path + "/messages")
                        and "cursor=" in r.url
                    )
                ):
                    page.locator("aside").get_by_text(
                        "Rich short page QA", exact=True
                    ).click()
                box = page.locator("[data-message-scroll]")
                expect(box).to_have_attribute("data-loaded", str(count))
                expect(box.locator("[data-history-edge]")).to_have_attribute(
                    "aria-busy", "true"
                )
                before = sample(box)
                assert before["max"] <= 1 and before["top"] <= 1, before
                assert page.evaluate("qaNative.touchmove===0&&qaNative.wheel===0")
                assert cursors == [initial["next_cursor"]] and len(held) == 1, cursors
                # The actual earlier request started with no possible native
                # scroll. Let it reach the disposable API and populate rows.
                with page.expect_response(
                    lambda r: (
                        r.ok
                        and urlparse(r.url).path.endswith(path + "/messages")
                        and "cursor=" in r.url
                    )
                ):
                    held.pop().continue_()
                page.wait_for_function(
                    "n=>Number(document.querySelector('[data-message-scroll]')?.dataset.loaded)>n",
                    arg=count,
                )
                auto = settle(box)
                assert auto["loaded"] > count, auto
                cdp = page.context.new_cdp_session(page)
                for _ in range(12):
                    if box.get_attribute("data-loaded") == "25":
                        break
                    native_up(page, box, cdp, 250)
                expect(box).to_have_attribute("data-loaded", "25")
                expect(box.locator("[data-history-edge]")).to_have_count(0)
                assert cursors == sorted(set(cursors), reverse=True), cursors
                assert_bounded_history_window(box)
                assert not errors, errors
                print(
                    f"PASS actual mobile rich response budget {count}/25, initial scroll extent {before['max']}px, automatic fill {auto['loaded']}, complete25 with unique decreasing cursors {cursors}",
                    flush=True,
                )
            finally:
                browser.close()
    finally:
        call(path, a, "DELETE")
        cleanup_users()


if __name__ == "__main__":
    main()
