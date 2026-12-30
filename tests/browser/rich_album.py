"""Real album/inline photo composer round trip on the disposable local stack."""
import io
import os
from pathlib import Path

from PIL import Image, ImageDraw
from playwright.sync_api import expect, sync_playwright

from tests.browser.support import account, call, cleanup_users, message_action, sign_in
from tests.local.guard import require_local_qa

CHAT = "Rich album QA"


def photo(index):
    """Distinct, tiny originals: test identity/order, not a shared cached image."""
    image = Image.new("RGB", (240 + index, 160), (index * 17 % 255, index * 31 % 255, index * 53 % 255))
    ImageDraw.Draw(image).text((12, 12), str(index), fill=(255, 255, 255))
    data = io.BytesIO()
    image.save(data, format="PNG")
    return {"name": f"album-{index:02}.png", "mimeType": "image/png", "buffer": data.getvalue()}


def staged(scope, names):
    # The button stays disabled across sequential uploads, so waiting for it
    # confirms the actual staging state rather than a fixed network sleep.
    expect(scope.get_by_role("button", name="Прикрепить файл", exact=True)).to_be_enabled()
    for name in names:
        expect(scope.get_by_role("img", name=name, exact=True)).to_be_visible()
    buttons = scope.get_by_role("button", name="В текст", exact=True)
    expect(buttons).to_have_count(len(names))
    expect(buttons.last).to_be_enabled()
    return buttons


def select_middle(field, prefix):
    """Move the native caret without introducing a synthetic PM transaction."""
    field.click()
    field.press("Control+a")
    field.press("Backspace")
    field.press_sequentially(prefix + "after")
    expect(field.locator("p")).to_have_text([prefix + "after"])
    # Set a native DOM Range at the exact text boundary (no EditorView/state
    # access and no synthetic transaction). Home/ArrowRight are unreliable
    # across platform line-wrap behavior. A real selectionchange lets
    # ProseMirror's DOMObserver synchronize the selection before insertion.
    result = field.evaluate(
        """async (el, prefix)=>{
          el.focus();
          const p=el.querySelector('p');
          const walker=document.createTreeWalker(p,NodeFilter.SHOW_TEXT);
          let node, remaining=prefix.length;
          while((node=walker.nextNode())){
            if(remaining<=node.length)break;
            remaining-=node.length;
          }
          if(!node)throw Error('Missing native caret boundary');
          const range=document.createRange();
          range.setStart(node,remaining);range.collapse(true);
          const selection=getSelection();
          selection.removeAllRanges();selection.addRange(range);
          document.dispatchEvent(new Event('selectionchange'));
          await new Promise(resolve=>requestAnimationFrame(()=>requestAnimationFrame(resolve)));
          const before=document.createRange();
          before.setStart(p,0);before.setEnd(selection.anchorNode,selection.anchorOffset);
          return {collapsed:selection.isCollapsed,before:before.toString(),inside:p.contains(selection.anchorNode)};
        }""", prefix
    )
    assert result == {"collapsed": True, "before": prefix, "inside": True}, result


def layout(scope, figure, size, align, alt, caption):
    figure.click()
    controls = scope.get_by_role("region", name="Изображение", exact=True)
    expect(controls).to_be_visible()
    controls.get_by_label("Размер", exact=True).select_option(size)
    controls.get_by_label("Выравнивание", exact=True).select_option(align)
    controls.get_by_label("Описание", exact=True).fill(alt)
    controls.get_by_label("Подпись", exact=True).fill(caption)
    expect(figure).to_have_attribute("data-size", size)
    expect(figure).to_have_attribute("data-align", align)
    return controls


def open_main_photo(page, picture):
    src = picture.get_attribute("src")
    assert src and src.startswith("blob:"), src
    picture.click()
    box = page.locator('div[class*="lightbox"]').filter(has=page.locator('img')).last
    expect(box).to_be_visible()
    expect(box.locator("img")).to_have_attribute("src", src)
    geometry = box.bounding_box()
    viewport = page.viewport_size
    assert geometry["width"] >= viewport["width"] - 2, geometry
    assert geometry["height"] >= viewport["height"] - 2, geometry
    box.get_by_role("button").click()
    expect(box).to_have_count(0)


def send_rich(page, composer):
    with page.expect_response(lambda response: response.url.endswith("/messages/rich") and response.request.method == "POST") as sent:
        composer.get_by_role("button", name="Отправить", exact=True).click()
    assert sent.value.ok, sent.value.text()
    return sent.value.json(), sent.value.request.post_data_json


def attachment_names(message):
    return [item["original_name"] for item in message["attachments"]]


def main_album(page, peer):
    composer = page.locator('[data-composer="timeline"]')
    field = composer.locator(".ProseMirror")
    expect(field).to_be_visible()
    input_file = composer.locator('input[type="file"]')
    originals = [photo(i) for i in range(10)]
    names = [item["name"] for item in originals]
    input_file.set_input_files(originals)
    staged(composer, names)
    # Removal from the middle and append in a new selection must preserve
    # the remaining order, not silently replace the whole album.
    preview = composer.get_by_role("img", name=names[4], exact=True).locator("..")
    preview.get_by_role("button", name="Удалить", exact=True).click()
    expect(composer.get_by_role("img", name=names[4], exact=True)).to_have_count(0)
    names.pop(4)
    extra = photo(10)
    input_file.set_input_files(extra)
    names.append(extra["name"])
    staged(composer, names)
    composer.get_by_role("img", name=names[1], exact=True).locator("..").get_by_role("button", name="Фото раньше", exact=True).click()
    names[0], names[1] = names[1], names[0]
    buttons = staged(composer, names)
    select_middle(field, "before")
    buttons.nth(1).click()
    figure = field.locator("figure[data-rich-image]")
    expect(figure).to_have_count(1)
    expect(field.locator("p")).to_have_text(["before", "after"])
    expect(figure.locator("img")).to_be_visible()
    photo_id = int(figure.get_attribute("data-rich-image"))
    controls = layout(composer, figure, "l", "right", "inline desktop", "A caption")
    # Inline reordering moves a real block and preserves neighbor text.
    controls.get_by_role("button", name="Выше", exact=True).click()
    expect(field.locator(":scope > :first-child")).to_have_attribute("data-rich-image", str(photo_id))
    controls.get_by_role("button", name="Ниже", exact=True).click()
    expect(field.locator(":scope > :nth-child(2)")).to_have_attribute("data-rich-image", str(photo_id))
    message, request = send_rich(page, composer)
    assert attachment_names(message) == names, message
    assert request["media_ids"] == [item["id"] for item in message["attachments"]], request
    assert message["rich_content"]["blocks"] == [
        {"type": "paragraph", "runs": [{"text": "before", "marks": []}]},
        {"type": "image", "attachment_id": photo_id, "size": "l", "align": "right", "alt": "inline desktop", "caption": "A caption"},
        {"type": "paragraph", "runs": [{"text": "after", "marks": []}]},
    ], message["rich_content"]
    assert photo_id == message["attachments"][1]["id"]
    row = peer.locator(f'[data-msg-id="{message["id"]}"]')
    rich = row.locator("[data-rich-content]")
    expect(rich.locator("p")).to_have_text(["before", "after"])
    rendered = rich.locator("figure")
    expect(rendered).to_have_attribute("data-size", "l")
    expect(rendered).to_have_attribute("data-align", "right")
    expect(rendered.locator("figcaption")).to_have_text("A caption")
    inline = rendered.get_by_role("img", name="inline desktop", exact=True)
    expect(inline).to_be_visible()
    # Inline attachment appears once, not again in the remaining nine.
    for name in [name for name in names if name != names[1]]:
        expect(row.get_by_role("img", name=name, exact=True)).to_have_count(1)
    expect(row.get_by_role("img", name=names[1], exact=True)).to_have_count(0)
    open_main_photo(peer, inline)
    print("PASS: ten physical files, remove/append, exact wire order, inline block between paragraphs, layout/reorder, peer decode/fullscreen", flush=True)


def mobile_thread(page, token, chat_id, root_id):
    page.set_viewport_size({"width": 360, "height": 780})
    row = page.locator(f'[data-msg-id="{root_id}"]')
    message_action(page, row, "Ответить в треде").click()
    panel = page.locator('section[aria-label="Треды"]')
    composer = panel.locator('[data-composer="thread"]')
    field = composer.locator(".ProseMirror")
    expect(field).to_be_visible()
    originals = [photo(i) for i in (11, 12, 13)]
    names = [item["name"] for item in originals]
    composer.locator('input[type="file"]').set_input_files(originals)
    buttons = staged(composer, names)
    select_middle(field, "thread ")
    buttons.nth(0).click()
    figure = field.locator("figure[data-rich-image]")
    layout(composer, figure, "full", "center", "thread photo", "Thread caption")
    assert page.evaluate("document.documentElement.scrollWidth <= document.documentElement.clientWidth"), "mobile composer horizontal overflow"
    message, request = send_rich(page, composer)
    assert request["thread_root_id"] == root_id
    assert attachment_names(message) == names
    reply = panel.locator(f'[data-thread-message-id="{message["id"]}"]')
    inline = reply.locator("[data-rich-content]").get_by_role("img", name="thread photo", exact=True)
    expect(inline).to_be_visible()
    assert inline.bounding_box()["width"] <= 360
    assert page.evaluate("document.documentElement.scrollWidth <= document.documentElement.clientWidth"), "mobile thread horizontal overflow"
    src = inline.get_attribute("src")
    inline.click()
    dialog = page.get_by_role("dialog", name="Фото", exact=True)
    expect(dialog).to_be_visible()
    expect(dialog.locator("img")).to_have_attribute("src", src)
    dialog.get_by_role("button", name="Закрыть", exact=True).click()
    expect(dialog).to_have_count(0)
    persisted = call(f"/chats/{chat_id}/threads/{root_id}/messages", token, "GET")
    saved = next(item for item in persisted["messages"] if item["id"] == message["id"])
    assert saved["rich_content"] == message["rich_content"]
    assert attachment_names(saved) == names
    print("PASS: 360px thread, 3-image send, full-width inline image, modal, no horizontal overflow", flush=True)


def main():
    require_local_qa(os.environ)
    admin = call("/auth/login", json={"username": "admin", "password": os.environ["ADMIN_PASSWORD"]})["access_token"]
    assert call("/capabilities", admin, "GET")["rich_v1_write_enabled"] is True
    alice, a, _ = account(admin)
    bob, b, bid = account(admin)
    cid = call("/chats/group", a, json={"name": CHAT, "member_ids": [bid]})["id"]
    root_id = call(f"/chats/{cid}/messages", b, json={"content": "Album root"})["id"]
    errors = []
    try:
        with sync_playwright() as pw:
            browser = pw.chromium.launch(**({"executable_path": os.environ["CHROMIUM_PATH"]} if os.getenv("CHROMIUM_PATH") else {}))
            page, peer = sign_in(browser, alice, errors), sign_in(browser, bob, errors)
            try:
                for target in (page, peer):
                    target.locator("aside").get_by_text(CHAT, exact=True).click()
                main_album(page, peer)
                mobile_thread(page, a, cid, root_id)
                assert not errors, errors
            except Exception:
                if result_dir := os.getenv("MESSENGER_QA_RESULTS"):
                    page.screenshot(path=str(Path(result_dir) / "rich-album-failure.png"))
                raise
            finally:
                browser.close()
    finally:
        call(f"/chats/{cid}", a, "DELETE")
        cleanup_users()


if __name__ == "__main__":
    main()
