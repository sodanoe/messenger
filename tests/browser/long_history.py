"""Run with python -m tests.browser.long_history on an isolated local stack."""

import os

from playwright.sync_api import sync_playwright

from tests.browser.support import assert_bounded_history_window, cleanup_users, WEB, account, call, user_password
from tests.support.isolated_browser_redis import reset_message_write_counter


def exercise(page, name, peer_token, group):
    errors = []
    page.set_default_timeout(15000)
    page.on("pageerror", lambda e: errors.append(str(e)))
    page.add_init_script("""
    const NativeWebSocket = window.WebSocket;
    window.WebSocket = class extends NativeWebSocket {
      constructor(url,...args) {
        super(url,...args);
        if (url.includes('/ws?ticket=')) window.chatSocket = this;
      }
    };
    """)
    page.goto(WEB)
    page.get_by_placeholder("admin").fill(name)
    page.locator('input[type="password"]').fill(user_password)
    page.get_by_text("Войти", exact=True).click()
    with page.expect_response(f"**/chats/{group}/read") as read_response:
        page.get_by_text("Long QA", exact=True).first.click()
    assert read_response.value.ok
    box = page.locator("[data-message-scroll]")
    rows = page.locator("[data-msg-id]")

    def loaded(count):
        page.wait_for_function(
            "n=>Number(document.querySelector('[data-message-scroll]')?.dataset.loaded)===n",
            arg=count,
        )

    loaded(50)
    # Native Chromium wheel events: near-tail micro-scroll must not erase the
    # intent of the following wheel gesture or jump back to the last row.
    rect = box.bounding_box()
    page.mouse.move(rect["x"] + rect["width"] / 2, rect["y"] + rect["height"] / 2)
    page.mouse.wheel(0, -20)
    page.wait_for_function("""() => {
        const el = document.querySelector('[data-message-scroll]');
        const distance = el.scrollHeight - el.clientHeight - el.scrollTop;
        return distance > 1 && distance <= 48;
    }""")
    page.mouse.wheel(0, -180)
    page.get_by_role("button", name="Вниз ↓").wait_for()
    page.wait_for_timeout(170)
    assert box.evaluate("el=>el.scrollHeight-el.clientHeight-el.scrollTop") > 48
    page.get_by_role("button", name="Вниз ↓").click()
    page.wait_for_function("""() => {
        const el = document.querySelector('[data-message-scroll]');
        return el.scrollHeight-el.clientHeight-el.scrollTop < 2;
    }""")
    print("Native near-tail wheel intent preserved")
    # Launch Chromium with a visible native scrollbar. Hold the thumb longer
    # than the intent grace period, then move it with a real mouse gesture.
    gutter = box.evaluate("el=>el.offsetWidth-el.clientWidth")
    assert gutter >= 2, "visible native scrollbar required for this scenario"
    rect = box.bounding_box()
    x = rect["x"] + rect["width"] - gutter / 2
    y = rect["y"] + rect["height"] - 8
    page.mouse.move(x, y)
    page.mouse.down()
    try:
        page.wait_for_timeout(1750)
        page.mouse.move(x, y - 40, steps=8)
    finally:
        page.mouse.up()
    page.get_by_role("button", name="Вниз ↓").wait_for()
    assert box.evaluate("el=>el.scrollHeight-el.clientHeight-el.scrollTop") > 48
    page.get_by_role("button", name="Вниз ↓").click()
    page.wait_for_function("""() => {
        const el = document.querySelector('[data-message-scroll]');
        return el.scrollHeight-el.clientHeight-el.scrollTop < 2;
    }""")
    print("Native scrollbar hold and drag preserved")
    peak = 0
    for target in range(100, 1001, 50):
        box.evaluate("el=>{el.dispatchEvent(new WheelEvent('wheel',{deltaY:-1000,bubbles:true}));el.scrollTop=25}")
        loaded(target)
        page.wait_for_timeout(170)
        peak = max(peak, assert_bounded_history_window(box))
    assert 0 < peak <= 100, peak
    print("1000 loaded, maximum mounted after each prepend", peak)
    page.get_by_title("Поиск по сообщениям", exact=True).click()
    query = page.get_by_placeholder("Поиск по сообщениям...")
    query.fill("line-0813-end")
    hit = rows.get_by_text("line-0813-end", exact=True)
    hit.wait_for()
    page.wait_for_timeout(450)
    assert 0 < hit.bounding_box()["y"] < 750
    query.fill("")
    page.keyboard.press("Escape")
    print(
        "down controls",
        page.locator("[data-message-scroll] + button").all_text_contents(),
    )
    page.get_by_role("button", name="Вниз ↓").click()
    rows.get_by_text("line-0999-end", exact=True).wait_for()
    print("Search into an unmounted row and return to tail passed")

    # The independent HTTP client keeps working while the app socket is closed.
    page.wait_for_function("window.chatSocket?.readyState===1")
    page.route("**/auth/ws/ticket", lambda r: r.abort())
    page.evaluate("window.chatSocket.close()")
    page.wait_for_function("window.chatSocket?.readyState===3")
    path = f"/chats/{group}/messages"
    for i in range(112):
        call(path, peer_token, json={"content": f"gap-{i:04d}"})
    page.unroute("**/auth/ws/ticket")
    page.evaluate("window.dispatchEvent(new Event('online'))")
    loaded(1112)
    rows.get_by_text("gap-0111", exact=True).wait_for()
    assert_bounded_history_window(box)
    page.get_by_title("Поиск по сообщениям", exact=True).click()
    query.fill("gap-0021")
    rows.get_by_text("gap-0021", exact=True).wait_for()
    assert not errors, errors
    print("112 offline messages, 1112 loaded, missing middle recovered")


def main():
    admin = call(
        "/auth/login",
        json={
            "username": os.getenv("ADMIN_USERNAME", "admin"),
            "password": os.environ["ADMIN_PASSWORD"],
        },
    )["access_token"]
    group = None
    try:
        name, a, _ = account(admin)
        _, b, peer = account(admin)
        group = call("/chats/group", a, json={"name": "Long QA", "member_ids": [peer]})[
            "id"
        ]
        for i in range(1000):
            text = f"line-{i:04d}-end"
            if i % 7 == 0 and i not in (813, 999):
                text += "\n" + ("длинное сообщение " * 20)
            call(f"/chats/{group}/messages", b, json={"content": text})
            # Bulk fixture population is intentionally not normal user traffic.
            # Reset only the synthetic account on the verified isolated Redis.
            if (i+1) % 200 == 0:
                reset_message_write_counter(peer)
        print("Test conversation populated")
        with sync_playwright() as pw:
            browser = pw.chromium.launch(
                executable_path=os.getenv("CHROMIUM_PATH"),
                ignore_default_args=["--hide-scrollbars"],
                args=["--disable-features=OverlayScrollbar"],
            )
            try:
                exercise(
                    browser.new_page(viewport={"width": 1280, "height": 800}),
                    name,
                    b,
                    group,
                )
            finally:
                browser.close()
    finally:
        if group is not None:
            call(f"/chats/{group}", a, "DELETE")
        cleanup_users()


if __name__ == "__main__":
    main()
