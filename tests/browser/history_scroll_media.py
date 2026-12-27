"""Actual delayed private images, native scrolling, automatic paging and tail CTA."""

import io
import json
import os
import re
from pathlib import Path
from urllib.parse import parse_qs, urlparse

from PIL import Image, ImageDraw
from playwright.sync_api import Error as PlaywrightError, expect, sync_playwright

from tests.browser.support import (
    WEB,
    account,
    assert_bounded_history_window,
    call,
    cleanup_users,
    user_password,
)
from tests.local.guard import require_local_qa

DOWN = re.compile(r"^(Вниз|Новые сообщения) ↓$")
SAMPLE = """el=>{
  const r=el.getBoundingClientRect(),top=r.top+el.clientTop,bottom=top+el.clientHeight;
  const row=[...el.querySelectorAll('[data-msg-id],[data-thread-message-id]')].find(n=>{
    const rect=n.getBoundingClientRect();return rect.bottom>top+.5&&rect.top<bottom-.5;
  });
  return {top:el.scrollTop,max:el.scrollHeight-el.clientHeight,loaded:Number(el.dataset.loaded||0),
    id:row?Number(row.dataset.msgId||row.dataset.threadMessageId):null,
    offset:row?row.getBoundingClientRect().top-top:null};
}"""


def shot(page, label, part):
    if directory := os.getenv("MESSENGER_QA_RESULTS"):
        page.screenshot(
            path=str(Path(directory) / f"history-scroll-{label}-{part}.png"),
            scale="css",
        )


def sample(box):
    return box.evaluate(SAMPLE)


def settle(box):
    # Wait for native movement to actually stop, then sample after a further
    # pair of rendered frames (not the transient pre-ResizeObserver DOM).
    box.evaluate("""async el=>{
      let old=el.scrollTop,quiet=0;
      for(let i=0;i<120&&quiet<7;i++){
        await new Promise(resolve=>requestAnimationFrame(resolve));
        const next=el.scrollTop;quiet=Math.abs(next-old)<.5?quiet+1:0;old=next;
      }
      await new Promise(resolve=>requestAnimationFrame(()=>requestAnimationFrame(resolve)));
    }""")
    return sample(box)


def login(page, user):
    page.set_default_timeout(12000)
    page.add_init_script("""window.qaNative={wheel:0,touchmove:0,keydown:0};
      for(const type of ['wheel','touchmove','keydown'])document.addEventListener(type,e=>{
        if(e.isTrusted)window.qaNative[type]++;
      },true);""")
    page.goto(WEB)
    page.get_by_placeholder("admin").fill(user)
    page.locator("input[type=password]").fill(user_password)
    page.get_by_role("button", name="Войти", exact=True).click()
    expect(page.get_by_title("Профиль", exact=True)).to_be_visible()


def tail(box):
    box.page.wait_for_function("""()=>{const el=document.querySelector('[data-message-scroll]');
      return el&&el.scrollHeight-el.clientHeight-el.scrollTop<2;}""")


def native_up(page, box, cdp, amount=220, midway=None):
    before = sample(box)
    rect = box.bounding_box()
    if cdp == "keyboard":
        # Playwright cannot wheel or synthesize touch drags in mobile WebKit.
        # Focus an actual visible row without scrolling, then use native
        # trusted keyboard input (and separately real touchscreen taps).
        assert box.evaluate("""el=>{
          const top=el.getBoundingClientRect().top,bottom=top+el.clientHeight;
          const row=[...el.querySelectorAll('[data-msg-id],[data-thread-message-id]')].find(n=>{
            const r=n.getBoundingClientRect();return r.bottom>top+1&&r.top<bottom-1;});
          if(!row)return false;row.focus({preventScroll:true});return true;
        }""")
        for step in range(max(1, round(amount / 40))):
            page.keyboard.press("ArrowUp")
            page.wait_for_timeout(20)
            if step == 1 and midway:
                midway()
    elif cdp:
        x = rect["x"] + rect["width"] * 0.55
        y = rect["y"] + rect["height"] * 0.18
        distance = min(amount, rect["height"] * 0.57)
        cdp.send(
            "Input.dispatchTouchEvent",
            {"type": "touchStart", "touchPoints": [{"x": x, "y": y}]},
        )
        try:
            for step in range(1, 6):
                cdp.send(
                    "Input.dispatchTouchEvent",
                    {
                        "type": "touchMove",
                        "touchPoints": [{"x": x, "y": y + distance * step / 5}],
                    },
                )
                page.wait_for_timeout(20)  # real finger movement cadence
                if step == 2 and midway:
                    midway()
        finally:
            cdp.send(
                "Input.dispatchTouchEvent", {"type": "touchEnd", "touchPoints": []}
            )
    else:
        page.mouse.move(
            rect["x"] + rect["width"] * 0.55, rect["y"] + rect["height"] * 0.5
        )
        page.mouse.wheel(0, -amount)
        if midway:
            settle(box)
            midway()
    after = settle(box)
    return before, after


def upload_photo(token, index, portrait):
    width, height = (100, 620 + index) if portrait else (900 + index, 50)
    output = io.BytesIO()
    image = Image.new("RGB", (width, height), ((index * 17) % 255, 100, 170))
    ImageDraw.Draw(image).rectangle(
        (5, 5, width - 5, height - 5), outline="white", width=4
    )
    image.save(output, format="PNG")
    return call(
        "/media/upload",
        token,
        files={"file": (f"original-{index}.png", output.getvalue(), "image/png")},
    )["id"]


def fixture(admin, profile_count):
    viewers = [account(admin) for _ in range(profile_count)]
    user, a, uid = viewers[0]
    _, b, bid = account(admin)
    members = [bid, *[v[2] for v in viewers[1:]]]
    cid = call(
        "/chats/group", a, json={"name": "Delayed history QA", "member_ids": members}
    )["id"]
    path = f"/chats/{cid}"
    ids = []
    photos = {}
    thread_photos = {}
    for i in range(100):
        fields = {"content": f"msg-{i:03d}"}
        portrait = i % 2 == 0
        if 69 <= i <= 74:
            fields["media_id"] = upload_photo(b, i, portrait)
        msg = call(path + "/messages", b, json=fields)
        ids.append(msg["id"])
        if "media_id" in fields:
            photos[msg["id"]] = (msg["media_url"], portrait)
    root = ids[80]
    for i in range(65):
        fields = {"content": f"thread-{i:03d}", "thread_root_id": root}
        portrait = i % 2 == 0
        if 37 <= i <= 42:
            fields["media_id"] = upload_photo(a, 200 + i, portrait)
        msg = call(path + "/messages", a, json=fields)
        if "media_id" in fields:
            thread_photos[msg["id"]] = (msg["media_url"], portrait)
    short = call(
        "/chats/group", a, json={"name": "Short history QA", "member_ids": members}
    )["id"]
    for i in range(65):
        call(f"/chats/{short}/messages", b, json={"content": f"short-{i:03d}"})
    return viewers, a, cid, short, ids, root, photos, thread_photos


class DelayedPhotos:
    def __init__(self, page, photos, boundary=False):
        self.page = page
        self.photos = photos
        self.held = {}
        self.released = set()
        self.boundary = boundary
        if boundary:
            # Native WebKit's Playwright routing can bypass fetch requests.
            # Delay only invocation of the original authorized fetch for
            # these exact synthetic image paths, preserving all args/signal.
            mapping = json.dumps({mid: url for mid, (url, _) in photos.items()})
            script = (
                """(paths=>{
              const original=window.fetch,held=new Map(),released=new Set();
              window.qaPhotoGate={
                ids:()=>[...held.keys()],
                release(id){released.add(String(id));const entry=held.get(String(id));
                  if(!entry)return false;held.delete(String(id));entry.run();return true;}
              };
              window.fetch=function(input,options){
                const args=arguments,receiver=this;
                const path=new URL(typeof input==='string'?input:input.url||String(input),location.href).pathname;
                const id=Object.keys(paths).find(key=>path.endsWith(paths[key]));
                if(!id||released.has(id))return original.apply(receiver,args);
                const signal=options?.signal||input?.signal;
                return new Promise((resolve,reject)=>{
                  if(signal?.aborted){reject(signal.reason||new DOMException('Aborted','AbortError'));return;}
                  const entry={run(){signal?.removeEventListener('abort',cancel);
                    original.apply(receiver,args).then(resolve,reject);}};
                  function cancel(){if(held.get(id)===entry)held.delete(id);
                    reject(signal.reason||new DOMException('Aborted','AbortError'));}
                  held.set(id,entry);signal?.addEventListener('abort',cancel,{once:true});
                });
              };
            })("""
                + mapping
                + ");"
            )
            page.add_init_script(script)
        else:
            page.route("**/media/**", self.intercept)

    def held_ids(self):
        if self.boundary:
            return [int(mid) for mid in self.page.evaluate("qaPhotoGate.ids()")]
        return list(self.held)

    def continue_request(self, mid):
        self.released.add(mid)
        if self.boundary:
            assert self.page.evaluate("mid=>qaPhotoGate.release(mid)", mid), mid
        else:
            self.held.pop(mid).continue_()

    def intercept(self, route):
        path = urlparse(route.request.url).path
        mid = next(
            (key for key, (url, _) in self.photos.items() if path.endswith(url)), None
        )
        if mid is None or mid in self.released:
            route.continue_()
        else:
            self.held[mid] = route

    def choose(self, box, selector, portrait=None):
        anchor = sample(box)["id"]
        return next(
            (
                mid
                for mid in sorted(self.held_ids(), reverse=True)
                if mid not in self.released
                and anchor
                and mid < anchor
                and box.locator(selector + f'="{mid}"]').count()
                and (portrait is None or self.photos[mid][1] == portrait)
            ),
            None,
        )

    def release(
        self, box, selector, mid, minimum_placeholder, *, above=True, preserve=True
    ):
        before = settle(box)
        assert before["id"] and (mid < before["id"] if above else mid > before["id"]), (
            mid,
            before,
        )
        row = box.locator(selector + f'="{mid}"]')
        pending = row.locator('[data-photo-state="pending"]')
        expect(pending).to_be_visible()
        reservation = pending.bounding_box()["height"]
        assert reservation >= minimum_placeholder - 1, (mid, reservation)
        row.evaluate("""el=>{
          const states=[];
          const capture=()=>{const frame=el.querySelector('[data-photo-state]'),img=frame?.querySelector('img');
            if(frame)states.push({state:frame.dataset.photoState,height:frame.getBoundingClientRect().height,
              hasSrc:Boolean(img?.getAttribute('src')),natural:img?.naturalHeight||0});};
          capture();
          const observer=new MutationObserver(capture);
          observer.observe(el,{subtree:true,childList:true,attributes:true,attributeFilter:['src','class','data-photo-state']});
          el.qaPhotoStates={states,observer};
        }""")
        url = self.photos[mid][0]
        with self.page.expect_response(
            lambda r: r.status == 200 and urlparse(r.url).path.endswith(url)
        ) as response:
            self.continue_request(mid)
        assert response.value.headers["content-type"].startswith("image/")
        ready = row.locator('[data-photo-state="ready"]')
        expect(ready).to_be_visible()
        dims = ready.locator("img").evaluate(
            "img=>[img.naturalWidth,img.naturalHeight]"
        )
        assert min(dims) > 0 and (dims[1] > dims[0]) == self.photos[mid][1], dims
        actual = ready.bounding_box()["height"]
        assert abs(actual - reservation) > 40, (reservation, actual, dims)
        after = settle(box)
        states = row.evaluate(
            "el=>{el.qaPhotoStates.observer.disconnect();const result=el.qaPhotoStates.states;delete el.qaPhotoStates;return result;}"
        )
        assert any(p["state"] == "pending" and p["hasSrc"] for p in states), states
        assert all(
            p["height"] >= reservation - 1 for p in states if p["state"] == "pending"
        ), states
        assert all(p["natural"] > 0 for p in states if p["state"] == "ready"), states
        if preserve:
            assert (
                after["id"] == before["id"]
                and abs(after["offset"] - before["offset"]) <= 2
            ), (mid, before, after)
            proof = (
                f"held row {before['id']} Δ {after['offset'] - before['offset']:.2f}px"
            )
        else:
            proof = "checking unreachable anchor at actual scroll bound"
        print(
            f"  actual photo {mid} {dims}: {reservation:.0f}→{actual:.1f}px; {proof}",
            flush=True,
        )
        return mid

    def finish(self, only=None):
        for mid in self.held_ids():
            if only is not None and mid not in only:
                continue
            try:
                self.continue_request(mid)
            except PlaywrightError:
                # The virtualized consumer may have unmounted and aborted
                # that request. Required photos above were actually decoded.
                pass


def verify_tall(browser, user, short, fault=False):
    page = browser.new_page(viewport={"width": 1366, "height": 2200})
    cursors = []

    def intercept(route):
        query = parse_qs(urlparse(route.request.url).query)
        cursor = query.get("cursor")
        if not cursor:
            route.continue_()
            return
        cursors.append(int(cursor[0]))
        if fault and len(cursors) == 1:
            # One injected non-advancing cursor, based on a real authorized
            # GET. The app must stop before merging it, then retry explicitly.
            response = route.fetch()
            assert response.ok
            body = response.json()
            body["next_cursor"] = cursors[0]
            route.fulfill(response=response, json=body)
        else:
            route.continue_()

    page.route(f"**/chats/{short}/messages?*", intercept)
    try:
        login(page, user)
        page.locator("aside").get_by_text("Short history QA", exact=True).click()
        box = page.locator("[data-message-scroll]")
        if fault:
            edge = box.locator("[data-history-edge]")
            retry = edge.get_by_role("button", name="Повторить", exact=True)
            expect(retry).to_be_visible()
            expect(box).to_have_attribute("data-loaded", "50")
            native_up(page, box, None, 250)
            expect(retry).to_be_visible()
            assert len(cursors) == 1, cursors
            retry.click()
        expect(box).to_have_attribute("data-loaded", "65")
        expect(box.get_by_text("short-000", exact=True)).to_be_visible()
        expect(box.locator("[data-history-edge]")).to_have_count(0)
        assert cursors and len(cursors) == (2 if fault else 1), cursors
        if fault:
            assert cursors[0] == cursors[1]
        print(
            "PASS tall viewport automatic fill"
            if not fault
            else "PASS injected repeated cursor stopped; explicit same-cursor retry succeeded",
            flush=True,
        )
    finally:
        page.close()


def down_action(page, box, touch, keyboard=False):
    button = page.get_by_role("button", name=DOWN)
    expect(button).to_be_visible()
    if touch:
        button.tap()
    elif keyboard:
        button.focus()
        expect(button).to_be_focused()
        button.press("Enter")
    else:
        rect = button.bounding_box()
        x, y = rect["x"] + rect["width"] / 2, rect["y"] + rect["height"] / 2
        # Approach across the hovered message underneath (actual reported
        # desktop failure); no force click or JS click is allowed.
        page.mouse.move(rect["x"] - 8, y)
        page.mouse.move(x, y, steps=8)
        assert button.evaluate("""el=>{const r=el.getBoundingClientRect();
          const hit=document.elementFromPoint(r.x+r.width/2,r.y+r.height/2);
          return hit===el||el.contains(hit);}""")
        page.mouse.click(x, y)
    tail(box)
    expect(button).to_have_count(0)


def positioned(box, locator):
    return locator.count() == 1 and locator.evaluate("""el=>{
      const r=el.getBoundingClientRect(),b=el.closest('[data-message-scroll]').getBoundingClientRect();
      return r.top<b.bottom-15&&r.bottom>b.top+15;
    }""")


def check_overlay_priority(page, box, cdp):
    # The raised tail CTA must still be below existing modal/portal surfaces.
    chosen = None
    for _ in range(7):
        for image in box.locator('[data-photo-state="ready"] img[alt=photo]').all():
            if positioned(box, image) and image.evaluate(
                "el=>el.naturalHeight>el.naturalWidth"
            ):
                chosen = image
                break
        if chosen is not None:
            break
        native_up(page, box, cdp, 100)
    assert chosen is not None
    row = chosen.locator("xpath=ancestor::*[@data-msg-id]")
    chosen.click()
    modal = page.locator('[class*="_lightbox_"]')
    expect(modal).to_be_visible()
    down = page.get_by_role("button", name=DOWN)
    expect(down).to_be_visible()
    assert down.evaluate("""el=>{const r=el.getBoundingClientRect();
      const hit=document.elementFromPoint(r.x+r.width/2,r.y+r.height/2);
      return hit!==el&&!el.contains(hit)&&Boolean(hit.closest('[class*="_lightbox_"]'));}""")
    modal.get_by_role("button").click()
    expect(modal).to_have_count(0)
    row.hover()
    row.get_by_role("button", name="Действия с сообщением", exact=True).click()
    menu = page.get_by_role("dialog", name="Действия с сообщением", exact=True)
    expect(menu).to_be_visible()
    action = menu.get_by_role("button").first
    assert action.evaluate("""el=>{const r=el.getBoundingClientRect();
      const hit=document.elementFromPoint(r.x+r.width/2,r.y+r.height/2);
      return el===hit||el.contains(hit);}""")
    page.keyboard.press("Escape")
    expect(menu).to_have_count(0)
    print(
        "  raised tail CTA remains beneath the actual photo lightbox/context menu",
        flush=True,
    )


def run_profile(
    browser,
    engine,
    params,
    viewer,
    cid,
    ids,
    root,
    photos,
    thread_photos,
    label,
    fault=False,
):
    page = browser.new_page(**params)
    errors = []
    page.on("pageerror", lambda e: errors.append(str(e)))
    delay = DelayedPhotos(
        page, {**photos, **thread_photos}, boundary=engine == "webkit"
    )
    requests = []
    thread_requests = []

    def count(request):
        url = urlparse(request.url)
        query = parse_qs(url.query)
        if "cursor" not in query:
            return
        if url.path.endswith(f"/chats/{cid}/messages"):
            requests.append(int(query["cursor"][0]))
        elif url.path.endswith(f"/chats/{cid}/threads/{root}/messages"):
            thread_requests.append(int(query["cursor"][0]))

    page.on("request", count)
    fault_sent = False

    def thread_fault(route):
        nonlocal fault_sent
        if parse_qs(urlparse(route.request.url).query).get("cursor") and not fault_sent:
            fault_sent = True
            route.fulfill(
                status=503,
                content_type="application/json",
                body='{"detail":"QA injected older-page failure"}',
            )
        else:
            route.continue_()

    if fault:
        page.route(f"**/chats/{cid}/threads/{root}/messages?*", thread_fault)
    touch = params.get("has_touch", False)
    cdp = (
        page.context.new_cdp_session(page)
        if touch and engine == "chromium"
        else "keyboard"
        if touch and engine == "webkit"
        else None
    )
    try:
        login(page, viewer[0])
        page.locator("aside").get_by_text("Delayed history QA", exact=True).click()
        box = page.locator("[data-message-scroll]")
        expect(box).to_have_attribute("data-loaded", "50")
        tail(box)
        selector = "[data-msg-id"
        for step in range(5):
            before_step, after_step = native_up(page, box, cdp, 160)
            if cdp == "keyboard" and step == 0:
                assert after_step["top"] < before_step["top"] - 1, (
                    before_step,
                    after_step,
                )
            if all(delay.choose(box, selector, p) in photos for p in (False, True)):
                break
        for portrait in (False, True):
            mid = delay.choose(box, selector, portrait)
            assert mid in photos, (label, mid, delay.held_ids(), sample(box))
            delay.release(box, selector, mid, 160)
        # Release another actually mounted older image during a real upward
        # gesture. Compare logical row identity, not numeric scrollTop (which
        # legitimately changes by the resized height above the viewport).
        moved = []

        def during():
            candidate = delay.choose(box, selector)
            if candidate in photos:
                moved.append(delay.release(box, selector, candidate, 160))

        previous, after = native_up(page, box, cdp, 110, midway=during)
        assert moved, (label, delay.held_ids(), previous, after)
        assert after["id"] <= previous["id"], (previous, after)
        assert requests == [], requests
        # Release other main paths without releasing thread photos yet.
        delay.finish(photos)
        settle(box)
        if engine == "chromium" and not touch:
            check_overlay_priority(page, box, cdp)
        shot(page, label, "held-main")
        for _ in range(28):
            if box.get_attribute("data-loaded") == "100":
                break
            native_up(page, box, cdp, 320)
        expect(box).to_have_attribute("data-loaded", "100")
        assert len(requests) == 1, requests
        assert_bounded_history_window(box)
        down_action(page, box, touch)
        if engine == "chromium" and not touch:
            native_up(page, box, cdp, 240)
            down_action(page, box, False, keyboard=True)
            native_up(page, box, cdp, 240)
            button = page.get_by_role("button", name=DOWN)
            button.focus()
            button.press("Space")
            tail(box)
            expect(button).to_have_count(0)
        rootrow = box.locator(f'[data-msg-id="{root}"]')
        for _ in range(10):
            if positioned(box, rootrow):
                break
            native_up(page, box, cdp, 160)
        assert positioned(box, rootrow)
        rootrow.get_by_title("Ответить в треде", exact=True).click()
        panel = page.get_by_role("region", name="Треды")
        thread = panel.locator('[class*="_scroll_"]')
        expect(thread.get_by_text("thread-064", exact=True)).to_be_visible()
        tselector = "[data-thread-message-id"
        for _ in range(8):
            native_up(page, thread, cdp, 160)
            if all(
                delay.choose(thread, tselector, p) in thread_photos
                for p in (False, True)
            ):
                break
        for portrait in (True, False):
            mid = delay.choose(thread, tselector, portrait)
            assert mid in thread_photos, (mid, delay.held_ids(), sample(thread))
            delay.release(thread, tselector, mid, 80)
        delay.finish()
        settle(thread)
        for _ in range(30):
            if thread.get_by_text("thread-000", exact=True).count():
                break
            if (
                fault
                and thread.get_by_role("button", name="Повторить", exact=True).count()
            ):
                break
            native_up(page, thread, cdp, 320)
        if fault:
            retry = thread.locator("[data-history-edge]").get_by_role(
                "button", name="Повторить", exact=True
            )
            expect(retry).to_be_visible()
            assert len(thread_requests) == 1, thread_requests
            native_up(page, thread, cdp, 180)
            assert len(thread_requests) == 1, thread_requests
            retry.click()
        expect(thread.get_by_text("thread-000", exact=True)).to_be_visible()
        expect(thread.locator("[data-history-edge]")).to_have_count(0)
        assert len(thread_requests) == (2 if fault else 1), thread_requests
        if fault:
            assert thread_requests[0] == thread_requests[1]
        assert page.evaluate(
            "qaNative.keydown>0"
            if cdp == "keyboard"
            else "qaNative.touchmove>0"
            if cdp
            else "qaNative.wheel>0"
        )
        assert not errors, errors
        shot(page, label, "thread")
        print(
            f"PASS {label}: actual delayed portrait/landscape, stationary ≤2px and native upward gesture, auto prepend main/thread, tail first hit/activation",
            flush=True,
        )
    except Exception:
        shot(page, label, "failure")
        raise
    finally:
        page.close()


def verify_unreachable(browser, admin, viewer):
    """Shrink below the viewport so the old offset is physically impossible."""
    _, peer, pid = account(admin)
    cid = call(
        "/chats/group",
        viewer[1],
        json={"name": "Clamped history QA", "member_ids": [pid]},
    )["id"]
    path = f"/chats/{cid}"
    photos = {}
    for i in range(45):
        fields = {"content": f"clamp-{i:03d}"}
        if i in (42, 43):
            fields["media_id"] = upload_photo(peer, 400 + i, i == 43)
        msg = call(path + "/messages", peer, json=fields)
        if "media_id" in fields:
            photos[msg["id"]] = (msg["media_url"], i == 43)
    page = browser.new_page(viewport={"width": 320, "height": 640})
    delay = DelayedPhotos(page, photos)
    try:
        login(page, viewer[0])
        page.locator("aside").get_by_text("Clamped history QA", exact=True).click()
        box = page.locator("[data-message-scroll]")
        expect(box).to_have_attribute("data-loaded", "45")
        tail(box)
        native_up(page, box, None, 90)
        before = settle(box)
        assert 48 < before["max"] - before["top"] < 140, before
        wide = next(mid for mid, (_, portrait) in photos.items() if not portrait)
        tall = next(mid for mid, (_, portrait) in photos.items() if portrait)
        assert before["id"] < wide < tall
        # The photo below the anchor will shrink by ~149px; the original
        # scrollTop is then outside the true scroll range. A strict same-row
        # assertion would be physically impossible for this one operation.
        delay.release(box, "[data-msg-id", wide, 160, above=False, preserve=False)
        clamped = settle(box)
        assert (
            clamped["max"] < before["top"] - 1
            and abs(clamped["top"] - clamped["max"]) <= 2
        ), (before, clamped)
        down = page.get_by_role("button", name=DOWN)
        expect(down).to_be_visible()  # geometry alone did not re-enable tail follow
        assert clamped["id"] < tall
        delay.release(box, "[data-msg-id", tall, 160, above=False)
        expanded = settle(box)
        assert expanded["max"] - expanded["top"] > 80, expanded
        expect(down).to_be_visible()
        down_action(page, box, False)
        print(
            "PASS unreachable old anchor: closest real clamp, unpinned intent through next photo growth, explicit tail returns",
            flush=True,
        )
    finally:
        page.close()
        call(path, viewer[1], "DELETE")


def main():
    require_local_qa(os.environ)
    admin = call(
        "/auth/login",
        json={"username": "admin", "password": os.environ["ADMIN_PASSWORD"]},
    )["access_token"]
    profiles = [("chromium", 1366, 768, None)]
    if os.getenv("QA_HISTORY_SCROLL_MATRIX") == "1":
        profiles.extend(
            [
                ("chromium", 320, 640, "Pixel 7"),
                ("chromium", 360, 780, "Pixel 7"),
                ("firefox", 1366, 768, None),
                ("webkit", 1366, 768, None),
                ("webkit", 390, 844, "iPhone 13"),
            ]
        )
    if subset := os.getenv("QA_HISTORY_SCROLL_PROFILES"):
        profiles = [p for p in profiles if f"{p[0]}-{p[1]}" in subset.split(",")]
        assert profiles, "No requested history profiles"
    viewers, a, cid, short, ids, root, photos, thread_photos = fixture(
        admin, len(profiles)
    )
    try:
        with sync_playwright() as pw:
            for index, (engine, width, height, device) in enumerate(profiles):
                args = (
                    {"executable_path": os.environ["CHROMIUM_PATH"]}
                    if engine == "chromium" and os.getenv("CHROMIUM_PATH")
                    else {}
                )
                browser = getattr(pw, engine).launch(**args)
                try:
                    if engine == "chromium" and width == 1366:
                        verify_tall(browser, viewers[index][0], short)
                        verify_tall(browser, viewers[index][0], short, True)
                    params = {
                        **(pw.devices[device] if device else {}),
                        "viewport": {"width": width, "height": height},
                    }
                    if engine == "chromium" and width == 320:
                        verify_unreachable(browser, admin, viewers[index])
                    run_profile(
                        browser,
                        engine,
                        params,
                        viewers[index],
                        cid,
                        ids,
                        root,
                        photos,
                        thread_photos,
                        f"{engine}-{width}",
                        fault=engine == "chromium" and width == 1366,
                    )
                finally:
                    browser.close()
    finally:
        for chat in (cid, short):
            call(f"/chats/{chat}", a, "DELETE")
        cleanup_users()


if __name__ == "__main__":
    main()
