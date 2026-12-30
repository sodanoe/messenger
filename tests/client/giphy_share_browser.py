"""Isolated browser sharing and recipient consent fixture; no real GIPHY calls."""

import os
from pathlib import Path
import socket
import subprocess
import tempfile
import time
import urllib.parse
import urllib.request

from playwright.sync_api import expect, sync_playwright

from tests.client.giphy_picker_browser import PNG

FRONTEND = Path(__file__).resolve().parents[2] / "frontend"
KEY = "fixture-only-giphy-web-key"
LINK = "https://giphy.com/gifs/fixture-AbC123"
HTML = '<div id="root"></div><script type="module" src="./fixture.jsx"></script>'
JSX = """
import React,{useState,useRef} from 'react';
import {createRoot} from 'react-dom/client';
import store from '../src/store/useAppStore';
import ComposerBox from '../src/components/ChatWindow/MessageInput/ComposerBox';
import RichComposer from '../src/components/ChatWindow/MessageInput/RichComposer';
import MessageGiphyPreviews from '../src/components/LocalGifPicker/GiphyMessagePreview';
import {richDraft} from '../src/utils/richContent';
import '../src/index.css';
localStorage.setItem('msng_token','synthetic-fixture-token');
store.setState({token:'synthetic-fixture-token',me:{id:7,can_manage_roles:true},sessionVersion:1});
const link='https://giphy.com/gifs/fixture-AbC123';
function App(){
 const [draft,setDraft]=useState('Before');
 const [sent,setSent]=useState(0);
 const [rich,setRich]=useState(richDraft({blocks:[{type:'paragraph',runs:[{text:'Rich before',marks:[]}]}]}));
 const plainRef=useRef(null),richRef=useRef(null);
 window.insertRich=()=>richRef.current.insertRichLink(link);
 const mention={items:[],inputProps:{},update(){},close(){},handleKey(){return false;},updateRich(){}};
 const format={id:'fixture-format',inputRef:plainRef,open:false,disabled:false,handleKey(){return false;},toggle(){},apply(){}};
 return <><ComposerBox scope="fixture" inputRef={plainRef} mention={mention} format={format} value={draft}
  placeholder="Plain draft" onChange={setDraft} onSend={()=>setSent(n=>n+1)} onFile={()=>{throw Error('unexpected upload')}}/>
  <output data-sent="">{sent}</output>
  <RichComposer inputRef={richRef} draft={rich} placeholder="Rich draft" disabled={false}
    ariaProps={{}} attachments={[]} onInput={doc=>setRich(richDraft(doc))}/>
  <output data-rich="">{JSON.stringify(rich.rich_content)}</output>
  <div data-recipient=""><MessageGiphyPreviews message={{id:1,content:link}}/></div>
  <div data-code=""><MessageGiphyPreviews message={{id:2,content:'`'+link+'`'}}/></div>
  <button onClick={()=>store.setState({me:{id:8,can_manage_roles:true},sessionVersion:2})}>Switch account</button></>;
}
createRoot(document.getElementById('root')).render(<App/>);
"""


def exercise(browser, url):
    context = browser.new_context(
        viewport={"width": 1000, "height": 920}, service_workers="block"
    )
    page = context.new_page()
    origin = urllib.parse.urlsplit(url)
    api_calls = []
    provider_calls = []
    unexpected = []
    errors = []
    available = True
    item = {
        "id": "AbC123",
        "type": "gif",
        "rating": "g",
        "title": "Fixture GIF",
        "username": "fixture artist",
        "url": LINK,
        "images": {
            "fixed_width": {
                "webp": "https://media1.giphy.com/media/AbC123/200.webp?cid=unchanged"
            },
            "fixed_height_small": {
                "webp": "https://media1.giphy.com/media/AbC123/100.webp?cid=unchanged"
            },
        },
    }

    def route(r):
        u = urllib.parse.urlsplit(r.request.url)
        if u.scheme == origin.scheme and u.netloc == origin.netloc:
            if not u.path.startswith("/api/v1/"):
                r.continue_()
                return
            api_calls.append(
                (
                    u.path,
                    r.request.method,
                    r.request.post_data_json if r.request.method != "GET" else None,
                )
            )
            if u.path == "/api/v1/users/me/giphy":
                r.fulfill(json={"online_available": available})
            elif u.path == "/api/v1/users/me/giphy/consent":
                assert r.request.post_data_json == {"accepted": True} and available
                r.fulfill(json={"api_key": KEY})
            elif u.path == "/api/v1/emojis/":
                r.fulfill(json={"emojis": []})
            else:
                unexpected.append(u.path)
                r.abort()
        elif u.netloc == "api.giphy.com":
            provider_calls.append((u.path, urllib.parse.parse_qs(u.query)))
            assert (
                "authorization" not in r.request.headers
                and "cookie" not in r.request.headers
            )
            if u.path == "/v1/gifs/search":
                r.fulfill(
                    json={
                        "meta": {"status": 200},
                        "pagination": {"count": 1, "offset": 0, "total_count": 1},
                        "data": [item],
                    },
                    headers={"access-control-allow-origin": "*"},
                )
            elif u.path == "/v1/gifs/AbC123":
                r.fulfill(
                    json={"meta": {"status": 200}, "data": item},
                    headers={"access-control-allow-origin": "*"},
                )
            else:
                unexpected.append(u.path)
                r.abort()
        elif u.netloc == "media1.giphy.com" and u.path in (
            "/media/AbC123/100.webp",
            "/media/AbC123/200.webp",
        ):
            assert u.query == "cid=unchanged"
            r.fulfill(content_type="image/png", body=PNG)
        else:
            unexpected.append(u.netloc)
            r.abort()

    page.route("**/*", route)
    page.on("pageerror", lambda e: errors.append(str(e)))
    page.goto(url)
    recipient = page.locator("[data-recipient]")
    expect(recipient.get_by_role("button", name="Показать GIF GIPHY")).to_be_visible()
    expect(
        page.locator("[data-code]").get_by_role("button", name="Показать GIF GIPHY")
    ).to_have_count(0)
    assert not api_calls and not provider_calls
    recipient.get_by_role("button", name="Показать GIF GIPHY").click()
    expect(
        recipient.get_by_role("button", name="Разрешить просмотр GIF GIPHY")
    ).to_be_visible()
    assert not provider_calls
    recipient.get_by_role("button", name="Разрешить просмотр GIF GIPHY").click()
    expect(recipient.get_by_alt_text("Fixture GIF")).to_be_visible()
    expect(recipient.get_by_alt_text("Powered By GIPHY")).to_be_visible()
    assert provider_calls == [("/v1/gifs/AbC123", {"api_key": [KEY], "rating": ["g"]})]
    recipient.get_by_role("button", name="Скрыть GIF GIPHY").click()
    expect(recipient.get_by_alt_text("Fixture GIF")).to_have_count(0)
    # Rich editor receives a canonical ordinary link mark, not a media asset.
    page.wait_for_function("typeof window.insertRich==='function'")
    page.get_by_label("Rich draft").click()
    page.get_by_label("Rich draft").press("End")
    assert page.evaluate("window.insertRich()")
    expect(page.locator("[data-rich]")).to_contain_text(LINK)
    rich = page.locator("[data-rich]").evaluate("el=>JSON.parse(el.textContent)")
    assert any(
        run["text"] == LINK and run["marks"] == [{"type": "link", "href": LINK}]
        for run in rich["blocks"][0]["runs"]
    ), rich
    # Real shared composer picker → insert public link, no send/upload.
    composer = page.locator('[data-composer="fixture"]')
    field = composer.get_by_label("Plain draft")
    field.click()
    field.press("End")
    composer.get_by_role("button", name="Эмодзи", exact=True).click()
    composer.get_by_role("button", name="Поиск GIPHY", exact=True).click()
    picker = composer.get_by_role("region", name="Поиск GIPHY")
    picker.get_by_role("button", name="Разрешить поиск GIPHY").click()
    picker.get_by_role("searchbox").fill("fixture")
    picker.get_by_role("button", name="Найти").click()
    picker.get_by_role("button", name="Вставить ссылку").click()
    expect(field).to_have_value("Before " + LINK)
    expect(page.locator("[data-sent]")).to_have_text("0")
    assert len(provider_calls) == 2
    # A switched account never inherits an already shown preview/consent.
    page.get_by_role("button", name="Switch account").click()
    expect(recipient.get_by_role("button", name="Показать GIF GIPHY")).to_be_visible()
    available = False
    recipient.get_by_role("button", name="Показать GIF GIPHY").click()
    expect(
        recipient.get_by_text(
            "GIF GIPHY недоступен. Используйте обычную ссылку в сообщении."
        )
    ).to_be_visible()
    assert len(provider_calls) == 2
    assert all("AbC123" not in str(call) for call in api_calls)
    assert not unexpected, unexpected
    assert not errors, errors
    context.close()


def main():
    with socket.socket() as sock:
        sock.bind(("127.0.0.1", 0))
        port = sock.getsockname()[1]
    with tempfile.TemporaryDirectory(prefix="giphy-share-qa-", dir=FRONTEND) as folder:
        root = Path(folder)
        (root / "index.html").write_text(HTML)
        (root / "fixture.jsx").write_text(JSX)
        url = f"http://127.0.0.1:{port}/{root.name}/"
        process = subprocess.Popen(
            [
                str(FRONTEND / "node_modules/.bin/vite"),
                "--host",
                "127.0.0.1",
                "--port",
                str(port),
                "--strictPort",
            ],
            cwd=FRONTEND,
            stdout=subprocess.DEVNULL,
            stderr=subprocess.DEVNULL,
        )
        try:
            for _ in range(50):
                if process.poll() is not None:
                    raise RuntimeError("local Vite exited")
                try:
                    with urllib.request.urlopen(url, timeout=1) as response:
                        if response.status == 200:
                            break
                except OSError:
                    time.sleep(0.1)
            else:
                raise RuntimeError("local Vite not ready")
            with sync_playwright() as pw:
                browser = pw.chromium.launch(executable_path=os.getenv("CHROMIUM_PATH"))
                try:
                    exercise(browser, url)
                finally:
                    browser.close()
        finally:
            process.terminate()
            process.wait(timeout=10)
    print(
        "PASS: recipient consent and direct mocked GIF-ID lookup; sender Markdown and Rich permalink, no send/upload"
    )


if __name__ == "__main__":
    main()
