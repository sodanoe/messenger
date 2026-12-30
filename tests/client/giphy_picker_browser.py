"""Local React component fixture. Every GIPHY request is intercepted, never sent."""

import base64
import os
from pathlib import Path
import socket
import subprocess
import tempfile
import time
import urllib.parse
import urllib.request

from playwright.sync_api import expect, sync_playwright

FRONTEND = Path(__file__).resolve().parents[2] / "frontend"
KEY = "fixture-only-giphy-web-key"
PNG = base64.b64decode(
    "iVBORw0KGgoAAAANSUhEUgAAAAEAAAABCAYAAAAfFcSJAAAACklEQVR42mNgAAAAAgABSK+kcQAAAABJRU5ErkJggg=="
)
HTML = '<div id="root"></div><script type="module" src="./fixture.jsx"></script>'
JSX = """
import React,{useState} from 'react';
import {createRoot} from 'react-dom/client';
import store from '../src/store/useAppStore';
import AdminGiphyPanel from '../src/components/Sidebar/AdminGiphyPanel';
import GiphySearchPanel from '../src/components/LocalGifPicker/GiphySearchPanel';
import '../src/index.css';
localStorage.setItem('msng_token','synthetic-fixture-token');
store.setState({token:'synthetic-fixture-token',me:{id:7,can_manage_roles:true},sessionVersion:1});
function App(){
 const [open,setOpen]=useState(true);
 return <><AdminGiphyPanel/><button onClick={()=>setOpen(!open)}>Toggle picker</button>
 <button onClick={()=>store.setState({me:{id:8,can_manage_roles:true},sessionVersion:2})}>Switch account</button>
 {open&&<GiphySearchPanel onClose={()=>setOpen(false)}/>}</>;
}
createRoot(document.getElementById('root')).render(<App/>);
"""


def exercise(browser, url):
    page = browser.new_page(viewport={"width": 360, "height": 700})
    page.add_init_script(
        """Object.defineProperty(navigator,'clipboard',{value:{writeText:async text=>{window.copiedLink=text;}}});"""
    )
    origin = urllib.parse.urlsplit(url)
    api_calls = []
    provider_calls = []
    unexpected = []
    errors = []
    configured = False
    enabled = False

    def route(r):
        nonlocal configured, enabled
        u = urllib.parse.urlsplit(r.request.url)
        if u.netloc == origin.netloc and u.scheme == origin.scheme:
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
            if u.path == "/api/v1/admin/giphy":
                if r.request.method == "PATCH":
                    body = r.request.post_data_json
                    action = body["action"]
                    if action == "save":
                        assert body["api_key"] == KEY
                        configured, enabled = True, False
                    elif action == "clear":
                        configured, enabled = False, False
                    elif action == "enable":
                        enabled = configured
                    elif action == "disable":
                        enabled = False
                r.fulfill(
                    json={
                        "configured": configured,
                        "enabled": enabled,
                        "deployment_ready": True,
                        "online_available": enabled,
                    }
                )
            elif u.path == "/api/v1/users/me/giphy":
                r.fulfill(json={"online_available": enabled})
            elif u.path == "/api/v1/users/me/giphy/consent":
                assert r.request.post_data_json == {"accepted": True} and enabled
                r.fulfill(json={"api_key": KEY})
            else:
                unexpected.append(u.path)
                r.abort()
        elif u.netloc == "api.giphy.com" and u.path == "/v1/gifs/search":
            provider_calls.append(urllib.parse.parse_qs(u.query))
            assert (
                "authorization" not in r.request.headers
                and "cookie" not in r.request.headers
            )
            r.fulfill(
                json={
                    "meta": {"status": 200},
                    "pagination": {"count": 1, "offset": 0, "total_count": 1},
                    "data": [
                        {
                            "id": "fixture",
                            "type": "gif",
                            "rating": "g",
                            "title": "Fixture GIF",
                            "username": "fixture artist",
                            "url": "https://giphy.com/gifs/fixture",
                            "images": {
                                "fixed_height_small": {
                                    "webp": "https://media1.giphy.com/media/fixture/100.webp?cid=unchanged"
                                }
                            },
                        }
                    ],
                },
                headers={"access-control-allow-origin": "*"},
            )
        elif u.netloc == "media1.giphy.com" and u.path == "/media/fixture/100.webp":
            assert u.query == "cid=unchanged"
            r.fulfill(content_type="image/png", body=PNG)
        else:
            unexpected.append(u.netloc)
            r.abort()

    page.route("**/*", route)
    page.on("pageerror", lambda e: errors.append(str(e)))
    page.goto(url)
    admin = page.get_by_role("region", name="GIPHY", exact=True)
    picker = page.get_by_role("region", name="Поиск GIPHY")
    expect(admin.get_by_text("Ожидает API-ключ")).to_be_visible()
    expect(
        picker.get_by_text("Онлайн-поиск GIPHY выключен администратором.")
    ).to_be_visible()
    admin.get_by_label("GIPHY Web API-ключ").fill(KEY)
    admin.get_by_role("button", name="Сохранить", exact=True).click()
    expect(admin.get_by_text("Ключ сохранён")).to_be_visible()
    expect(admin.get_by_label("GIPHY Web API-ключ")).to_have_value("")
    assert not provider_calls
    page.once("dialog", lambda d: d.accept())
    admin.get_by_role("button", name="Разрешить GIPHY", exact=True).click()
    expect(admin.get_by_text("Готов к подтверждению пользователем")).to_be_visible()
    page.get_by_role("button", name="Toggle picker").click()
    page.get_by_role("button", name="Toggle picker").click()
    expect(picker.get_by_role("button", name="Разрешить поиск GIPHY")).to_be_visible()
    assert not provider_calls
    picker.get_by_role("button", name="Разрешить поиск GIPHY").click()
    textbox = picker.get_by_role("searchbox")
    expect(textbox).to_be_visible()
    assert not provider_calls
    textbox.fill("fixture & query")
    assert not provider_calls
    picker.get_by_role("button", name="Найти").click()
    expect(picker.get_by_text("Fixture GIF", exact=True)).to_be_visible()
    expect(picker.get_by_text("fixture artist", exact=True)).to_be_visible()
    expect(picker.get_by_alt_text("Powered By GIPHY")).to_be_visible()
    assert len(provider_calls) == 1
    assert provider_calls[0] == {
        "api_key": [KEY],
        "q": ["fixture & query"],
        "limit": ["12"],
        "offset": ["0"],
        "rating": ["g"],
    }
    picker.get_by_role("button", name="Копировать ссылку").click()
    expect(picker.get_by_text("Ссылка GIPHY скопирована")).to_be_visible()
    assert page.evaluate("window.copiedLink") == "https://giphy.com/gifs/fixture"
    assert not any("fixture & query" in str(call) for call in api_calls)
    page.get_by_role("button", name="Switch account").click()
    expect(picker.get_by_role("button", name="Разрешить поиск GIPHY")).to_be_visible()
    expect(picker.get_by_text("Fixture GIF", exact=True)).to_have_count(0)
    assert len(provider_calls) == 1
    assert not unexpected, unexpected
    assert not errors, errors
    page.close()


def main():
    with socket.socket() as sock:
        sock.bind(("127.0.0.1", 0))
        port = sock.getsockname()[1]
    with tempfile.TemporaryDirectory(prefix="giphy-qa-", dir=FRONTEND) as folder:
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
        "PASS: synthetic GIPHY admin setup, explicit consent, provider-preview/copy, account change; no live provider call"
    )


if __name__ == "__main__":
    main()
