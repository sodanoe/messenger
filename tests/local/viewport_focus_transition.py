"""Actual built Messenger SPA in isolated local desktop WebKit with synthetic
mobile visualViewport events. No backend/account or OS software keyboard.
Replays reported stale top/height pairing (WebKit #237851); not device QA."""

import argparse
import contextlib
import functools
import http.server
import json
import pathlib
import threading
import urllib.parse
from playwright.sync_api import sync_playwright, expect

VIEWPORT = r"""
(() => {
  const visual = new EventTarget();
  let height = null, top = 0, scale = 1;
  Object.defineProperties(visual, {
    height:{get:()=>height ?? innerHeight}, width:{get:()=>innerWidth},
    offsetTop:{get:()=>top}, offsetLeft:{get:()=>0}, scale:{get:()=>scale},
  });
  Object.defineProperty(window,'visualViewport',{configurable:true,value:visual});
  window.__testViewport=(h,t,kind='resize',s=1)=>{
    height=h;top=t;scale=s;
    if(kind)visual.dispatchEvent(new Event(kind));
  };
  localStorage.setItem('msng_token','synthetic-local-fixture');
})();
"""
LIMITS = dict(
    plain_codepoints=32768,
    canonical_utf8_bytes=196608,
    raw_http_bytes=524288,
    blocks=256,
    list_items_total=256,
    runs_total=1024,
    marks_per_run=5,
    link_runs_raw=128,
    href_codepoints=2048,
    title_codepoints=256,
    language_ascii=32,
    json_depth=16,
    mention_occurrences=256,
)
ME = {
    "id": 101,
    "username": "fixture-user",
    "display_name": "Fixture",
    "is_admin": False,
    "notification_level": "none",
}
CHAT = {
    "id": 27,
    "type": "group",
    "name": "Viewport QA",
    "member_count": 2,
    "has_unread": False,
    "last_message_id": None,
    "last_message": "",
    "updated_at": "2026-01-01T00:00:00Z",
    "role": "member",
    "notifications_muted": True,
}
METRICS = """() => {
 const root=document.querySelector('#root').getBoundingClientRect(), el=document.querySelector('[data-composer="timeline"] [contenteditable=true], [data-composer="timeline"] textarea');
 const editor=el.getBoundingClientRect(), row=document.querySelector('[data-composer="timeline"] [data-composer-row]').getBoundingClientRect();
 const send=document.querySelector('[data-composer="timeline"] button[type=submit]').getBoundingClientRect();
 return {top:root.top,height:root.height,bottom:root.bottom,editorTop:editor.top,editorBottom:editor.bottom,rowBottom:row.bottom,
  innerHeight,innerWidth,scrollX,scrollY,sendTop:send.top,sendBottom:send.bottom,sendLeft:send.left,sendRight:send.right,sendHeight:send.height,rawHeight:visualViewport.height,rawTop:visualViewport.offsetTop,focused:document.activeElement===el,tag:el.tagName};
}"""


class Quiet(http.server.SimpleHTTPRequestHandler):
    def log_message(self, *args):
        pass


@contextlib.contextmanager
def local_site(dist):
    handler = functools.partial(Quiet, directory=str(dist.resolve()))
    server = http.server.ThreadingHTTPServer(("127.0.0.1", 0), handler)
    threading.Thread(target=server.serve_forever, daemon=True).start()
    try:
        yield f"http://127.0.0.1:{server.server_port}"
    finally:
        server.shutdown()
        server.server_close()


def mocked(page, origin, rich):
    calls = []

    def route(r):
        u = urllib.parse.urlsplit(r.request.url)
        if not r.request.url.startswith(origin + "/"):
            r.abort()
            return
        if not u.path.startswith("/api/v1/"):
            r.continue_()
            return
        p = u.path[len("/api/v1") :]
        calls.append(p)
        if p == "/users/me":
            data = ME
        elif p == "/chats/":
            data = {"chats": [CHAT]}
        elif p == "/chats/27/messages":
            data = {"messages": [], "next_cursor": None, "sync_cursor": None}
        elif p == "/capabilities":
            data = {
                "message_content_formats": ["markdown-v1", "rich-v1"],
                "rich_v1_write_enabled": rich,
                "rich_v1_limits": LIMITS,
            }
        elif p == "/auth/ws/ticket":
            r.fulfill(status=503, json={"detail": "fixture intentionally offline"})
            return
        elif p == "/emojis/":
            data = {"emojis": []}
        else:
            data = {
                "items": [],
                "members": [],
                "messages": [],
                "threads": [],
                "mentions": [],
                "users": [],
                "chats": [],
                "unread_count": 0,
                "count": 0,
                "next_cursor": None,
                "sync_cursor": None,
            }
        r.fulfill(status=200, json=data)

    page.route("**/*", route)
    return calls


def record(page, step, log):
    m = page.evaluate(METRICS)
    m["step"] = step
    log.append(m)
    return m


def scenario(
    browser, origin, profile, rich, expect_stable, output, width=390, height=844
):
    keyboard_height = 417 if height >= 844 else 330
    paired_top = height - keyboard_height - 47
    ua = "Mozilla/5.0 (iPhone; CPU iPhone OS 18_0 like Mac OS X) AppleWebKit/605.1.15 Version/18.0 Mobile Safari/604.1"
    ctx = browser.new_context(
        viewport={"width": width, "height": height},
        is_mobile=True,
        has_touch=True,
        device_scale_factor=2,
        user_agent=ua,
        service_workers="block",
    )
    page = ctx.new_page()
    page.add_init_script(VIEWPORT)
    calls = mocked(page, origin, rich)
    errors = []
    page.on("pageerror", lambda e: errors.append(str(e)))
    try:
        page.goto(origin + "/")
        page.locator("aside").get_by_text("Viewport QA", exact=True).click()
        selector = '[data-composer="timeline"] ' + (
            "[contenteditable=true]" if rich else "textarea"
        )
        editor = page.locator(selector)
        expect(editor).to_be_visible(timeout=12000)
        expect(editor).not_to_be_focused()
        page.wait_for_timeout(150)
        editor.tap()
        expect(editor).to_be_focused()
        frames = []
        before = record(page, "focused", frames)
        # Exact stale-offset sequence reported in WebKit #237851.
        page.evaluate("h=>window.__testViewport(h,0,'resize')", keyboard_height)
        page.wait_for_timeout(42)
        transient = record(page, "height-only/stale-offset", frames)
        page.evaluate(
            "([h,t])=>window.__testViewport(h,t,'scroll')",
            [keyboard_height, paired_top],
        )
        page.wait_for_timeout(100)
        final = record(page, "paired-settled", frames)
        assert before["innerHeight"] == height and final["innerHeight"] == height, (
            frames
        )
        assert (
            abs(final["top"] - paired_top) <= 1
            and abs(final["height"] - keyboard_height) <= 1
        ), frames
        assert final["focused"] and final["tag"] == ("DIV" if rich else "TEXTAREA"), (
            frames
        )
        assert final["editorBottom"] <= paired_top + keyboard_height + 1, frames
        assert (
            final["editorTop"] >= paired_top - 1
            and final["scrollX"] == 0
            and final["scrollY"] == 0
        ), frames
        assert (
            final["sendTop"] >= paired_top - 1
            and final["sendBottom"] <= paired_top + keyboard_height + 1
        ), frames
        assert (
            final["sendLeft"] >= 0
            and final["sendRight"] <= width + 1
            and final["sendHeight"] >= 44
        ), frames
        # The useful signal: the intermediate layout moved far upward,
        # then moved down again once the delayed offset arrived.
        jump = final["rowBottom"] - transient["rowBottom"]
        if expect_stable:
            assert abs(jump) < 70, frames
        else:
            assert jump > paired_top - 80, frames
        print(
            profile,
            "rich" if rich else "plain",
            "delayed-offset jump",
            round(jump, 1),
            json.dumps(frames),
        )
        page.screenshot(
            path=str(output / f"{profile}-{'rich' if rich else 'plain'}-settled.png")
        )
        # A genuinely top-zero keyboard must still settle, not be ignored.
        editor.evaluate("el=>el.blur()")
        page.evaluate("h=>window.__testViewport(h,0,'resize')", height)
        page.wait_for_timeout(100)
        editor.tap()
        expect(editor).to_be_focused()
        page.evaluate("h=>window.__testViewport(h,0,'resize')", keyboard_height)
        page.wait_for_timeout(135)
        valid = record(page, "valid-zero-offset", frames)
        assert (
            abs(valid["height"] - keyboard_height) <= 1
            and abs(valid["top"]) <= 1
            and valid["focused"]
        ), frames
        # A paired pan is applied immediately rather than debounced.
        editor.evaluate("el=>el.blur()")
        page.evaluate("h=>window.__testViewport(h,0,'resize')", height)
        page.wait_for_timeout(100)
        editor.tap()
        expect(editor).to_be_focused()
        page.evaluate("h=>window.__testViewport(h,48,'resize')", keyboard_height)
        page.wait_for_timeout(42)
        atomic = record(page, "valid-atomic-pan", frames)
        assert (
            abs(atomic["height"] - keyboard_height) <= 1
            and abs(atomic["top"] - 48) <= 1
        ), frames
        if expect_stable:
            # The documented top can correct without a fresh event. The
            # bounded timer must read both latest geometry members.
            editor.evaluate("el=>el.blur()")
            page.evaluate("h=>window.__testViewport(h,0,'resize')", height)
            page.wait_for_timeout(100)
            editor.tap()
            expect(editor).to_be_focused()
            page.evaluate("h=>window.__testViewport(h,0,'resize')", keyboard_height)
            page.wait_for_timeout(42)
            page.evaluate(
                "([h,t])=>window.__testViewport(h,t,null)",
                [keyboard_height, paired_top],
            )
            page.wait_for_timeout(100)
            silent = record(page, "silent-delayed-top", frames)
            assert (
                abs(silent["height"] - keyboard_height) <= 1
                and abs(silent["top"] - paired_top) <= 1
                and silent["focused"]
            ), frames
        assert not errors, errors
        (output / f"{profile}-{'rich' if rich else 'plain'}.json").write_text(
            json.dumps({"frames": frames, "calls": calls}, indent=2)
        )
    finally:
        ctx.close()


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("--dist", type=pathlib.Path, required=True)
    parser.add_argument("--output", type=pathlib.Path, required=True)
    parser.add_argument("--expect-stable", action="store_true")
    parser.add_argument(
        "--compact",
        action="store_true",
        help="also test 320 and 360 pixel narrow layouts",
    )
    args = parser.parse_args()
    args.output.mkdir(parents=True, exist_ok=True)
    with local_site(args.dist) as origin, sync_playwright() as pw:
        browser = pw.webkit.launch()
        try:
            sizes = (
                ((390, 844), (320, 700), (360, 780)) if args.compact else ((390, 844),)
            )
            for width, height in sizes:
                for rich in (False, True):
                    scenario(
                        browser,
                        origin,
                        "webkit-iphone-emulated"
                        if width == 390
                        else f"webkit-iphone-{width}",
                        rich,
                        args.expect_stable,
                        args.output,
                        width,
                        height,
                    )
        finally:
            browser.close()
    print(
        "PASS: actual locally built SPA, WebKit delayed visualViewport event replay; not physical iOS keyboard"
    )


if __name__ == "__main__":
    main()
