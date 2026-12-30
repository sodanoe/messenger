"""Loopback-only built SPA replay: keyboard + ten photos + multiline editor.

The visualViewport is synthetic. Browser engine layout/input is real; this
does not emulate the physical software keyboard. No backend/account/media
service is used, and all photo bytes are generated locally.
"""

import argparse
import io
import json
import pathlib
import re
import urllib.parse

from PIL import Image
from playwright.sync_api import expect, sync_playwright

from tests.local.viewport_focus_transition import VIEWPORT, local_site, mocked


ROOT = {
    "id": 10,
    "sender_id": 102,
    "sender_username": "fixture",
    "content": "Fixture thread root",
    "created_at": "2026-01-01T00:00:00Z",
    "reactions": [],
}
REPLY = {**ROOT, "id": 11, "content": "Earlier reply", "thread_root_id": 10}
METRICS = """scope => {
  const box = document.querySelector('#root').getBoundingClientRect();
  const composer = document.querySelector('[data-composer="'+scope+'"]');
  const editor = composer.querySelector('[contenteditable=true], textarea');
  const row = composer.querySelector('[data-composer-row]').getBoundingClientRect();
  const send = composer.querySelector('button[type=submit]').getBoundingClientRect();
  const attach = composer.querySelector('button[aria-label="Прикрепить файл"]').getBoundingClientRect();
  const toolbar = composer.querySelector('[aria-label="Панель форматирования"]').getBoundingClientRect();
  const tray = composer.querySelector('button[aria-label="Фото раньше"]').parentElement.parentElement.parentElement;
  const r = editor.getBoundingClientRect(), c = composer.getBoundingClientRect();
  return {top:box.top,bottom:box.bottom,width:box.width,editorTop:r.top,editorBottom:r.bottom,
    composerTop:c.top,composerBottom:c.bottom,rowBottom:row.bottom,sendTop:send.top,sendBottom:send.bottom,
    sendLeft:send.left,sendRight:send.right,sendHeight:send.height,attachHeight:attach.height,
    toolbarTop:toolbar.top,toolbarBottom:toolbar.bottom,trayHeight:tray.clientHeight,trayScrollHeight:tray.scrollHeight,
    focused:document.activeElement===editor,scrollX,scrollY};
}"""


def scenario(browser, origin, width, height, keyboard_height, rich, scope):
    ctx = browser.new_context(
        viewport={"width": width, "height": height},
        is_mobile=True,
        has_touch=True,
        device_scale_factor=2,
        service_workers="block",
    )
    page = ctx.new_page()
    page.add_init_script(VIEWPORT)
    mocked(page, origin, rich)
    errors = []
    page.on("pageerror", lambda error: errors.append(str(error)))
    uploads = []
    source = io.BytesIO()
    Image.new("RGB", (16, 16), "teal").save(source, "PNG")
    png = source.getvalue()

    def media(route):
        path = urllib.parse.urlsplit(route.request.url).path
        if path.endswith("/policy"):
            route.fulfill(json={"max_upload_bytes": 10 * 1024**2, "max_upload_mb": 10})
        elif path.endswith("/reuse"):
            route.fulfill(json={"media": None})
        elif path.endswith("/upload") and route.request.method == "POST":
            number = len(uploads) + 1
            uploads.append(number)
            route.fulfill(json={
                "id": number, "url": f"/media/fixture-{number}.png",
                "original_name": f"photo-{number}.png", "size": len(png),
            })
        else:
            route.fulfill(status=200, content_type="image/png", body=png)

    def threads(route):
        path = urllib.parse.urlsplit(route.request.url).path
        if path.endswith("/threads/"):
            route.fulfill(json={"threads": [{
                "root_id": 10, "root": ROOT, "last_reply": REPLY, "reply_count": 1,
            }], "next_cursor": None})
        elif path.endswith("/messages"):
            route.fulfill(json={"root": ROOT, "messages": [REPLY], "reply_count": 1, "next_cursor": None})
        else:
            route.fulfill(json={})

    page.route(origin + "/api/v1/media/**", media)
    page.route(origin + "/api/v1/chats/27/threads/**", threads)
    page.route(re.compile(re.escape(origin) + r"/api/v1/chats/27/messages(?:\?.*)?$"),
               lambda route: route.fulfill(json={"messages": [ROOT], "next_cursor": None, "sync_cursor": None}))
    try:
        page.goto(origin + "/")
        page.locator("aside").get_by_text("Viewport QA", exact=True).click()
        if scope == "thread":
            page.get_by_role("button", name="Треды", exact=True).tap()
            page.locator('section[aria-label="Треды"]').get_by_text(ROOT["content"], exact=True).tap()
        else:
            row = page.locator(f'[data-msg-id="{ROOT["id"]}"]')
            row.get_by_role("button", name="Действия с сообщением", exact=True).tap()
            page.get_by_role("dialog", name="Действия с сообщением", exact=True).get_by_role(
                "button", name="Ответить", exact=True
            ).tap()
        composer = page.locator(f'[data-composer="{scope}"]')
        editor = composer.locator("[contenteditable=true]" if rich else "textarea")
        expect(editor).to_be_visible(timeout=12000)
        composer.locator('input[type="file"]').set_input_files([
            {"name": f"photo-{i}.png", "mimeType": "image/png", "buffer": png}
            for i in range(10)
        ])
        earlier = composer.get_by_role("button", name="Фото раньше", exact=True)
        expect(earlier).to_have_count(10, timeout=20000)
        expect(composer.locator("img")).to_have_count(10, timeout=10000)
        assert len(uploads) == 10
        editor.tap()
        editor.fill("\n".join(f"Multiline draft {i}" for i in range(8)))
        expect(editor).to_be_focused()
        composer.get_by_role("button", name="Форматирование текста", exact=True).tap()
        toolbar = composer.get_by_role("group", name="Панель форматирования", exact=True)
        expect(toolbar).to_be_visible()
        editor.tap()
        page.evaluate("([h,t])=>window.__testViewport(h,t,'resize')", [keyboard_height, height-keyboard_height-47])
        page.wait_for_function(
            "h=>Math.abs(document.querySelector('#root').getBoundingClientRect().height-h)<1",
            arg=keyboard_height,
        )
        m = page.evaluate(METRICS, scope)
        assert m["focused"] and m["scrollX"] == 0 and m["scrollY"] == 0, m
        assert m["top"] <= m["editorTop"] < m["editorBottom"] <= m["bottom"] + 1, m
        assert m["composerBottom"] <= m["bottom"] + 1 and m["rowBottom"] <= m["bottom"] + 1, m
        assert m["top"] <= m["sendTop"] < m["sendBottom"] <= m["bottom"] + 1, m
        assert m["sendLeft"] >= 0 and m["sendRight"] <= width + 1, m
        assert m["sendHeight"] >= 44 and m["attachHeight"] >= 44, m
        assert m["top"] <= m["toolbarTop"] < m["toolbarBottom"] <= m["bottom"] + 1, m
        assert 0 < m["trayHeight"] < m["trayScrollHeight"], m
        # The tenth photo can still be scrolled into view and reordered.
        names = composer.locator("img").evaluate_all("images=>images.map(img=>img.alt)")
        earlier.last.scroll_into_view_if_needed()
        earlier.last.tap()
        expect(earlier).to_have_count(10)
        expect(composer.locator("img").nth(8)).to_have_attribute("alt", names[9])
        expect(composer.locator("img").nth(9)).to_have_attribute("alt", names[8])
        # Restoring viewport retains the same editor/album.
        page.evaluate("h=>window.__testViewport(h,0,'resize')", height)
        page.wait_for_function("h=>Math.abs(document.querySelector('#root').getBoundingClientRect().height-h)<1", arg=height)
        expect(editor).to_be_visible()
        expect(earlier).to_have_count(10)
        restored = page.evaluate(METRICS, scope)
        assert restored["composerBottom"] <= restored["bottom"] + 1 and restored["rowBottom"] <= restored["bottom"] + 1, restored
        assert restored["trayHeight"] > m["trayHeight"], (m, restored)
        assert not errors, errors
        print("PASS", width, height, ("rich" if rich else "plain"), scope, json.dumps(m))
    finally:
        ctx.close()


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("--dist", type=pathlib.Path, required=True)
    parser.add_argument("--engine", choices=("webkit", "chromium"), default="webkit")
    parser.add_argument("--chromium-path")
    args = parser.parse_args()
    with local_site(args.dist) as origin, sync_playwright() as pw:
        browser = getattr(pw, args.engine).launch(**(
            {"executable_path": args.chromium_path} if args.engine == "chromium" and args.chromium_path else {}
        ))
        try:
            for width, height, keyboard_height in ((320, 568, 260), (320, 700, 330), (360, 780, 330)):
                for rich in (False, True):
                    for scope in ("timeline", "thread"):
                        scenario(browser, origin, width, height, keyboard_height, rich, scope)
        finally:
            browser.close()
    print("PASS: real browser layout, synthetic keyboard and album; not physical device QA")


if __name__ == "__main__":
    main()
