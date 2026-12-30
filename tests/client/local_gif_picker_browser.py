"""Isolated component test: no Messenger API, no third-party GIFs.

Install the existing frontend dependencies, then run with Playwright and PIL:
  CHROMIUM_PATH=/usr/bin/google-chrome python -m tests.client.local_gif_picker_browser
"""
import io
import os
import re
from pathlib import Path
import socket
import subprocess
import tempfile
import time
import urllib.request

from PIL import Image
from playwright.sync_api import expect, sync_playwright

FRONTEND = Path(__file__).resolve().parents[2] / "frontend"
HTML = '<div id="root"></div><script type="module" src="./fixture.jsx"></script>'
JSX = """
import React,{useState} from 'react';
import {createRoot} from 'react-dom/client';
import LocalGifPicker from '../src/components/LocalGifPicker/LocalGifPicker';
import * as cache from '../src/utils/localGifCache';
import '../src/index.css';
window.qaCache=cache;
function App(){
 const [account,setAccount]=useState(7);
 const [picked,setPicked]=useState('');
 return <>
  <button onClick={()=>setAccount(7)}>Account 7</button>
  <button onClick={()=>setAccount(8)}>Account 8</button>
  <output>{picked}</output>
  <LocalGifPicker accountId={account} onPick={file=>setPicked(file.name+':'+file.type)}/>
 </>;
}
createRoot(document.getElementById('root')).render(<App/>);
"""


def gif(index):
    buffer = io.BytesIO()
    Image.new("RGB", (4, 4), (index, index * 2 % 256, index * 7 % 256)).save(buffer, "GIF")
    return buffer.getvalue()


def exercise(browser, url):
    page = browser.new_page(viewport={"width": 360, "height": 700})
    requests = []
    page.on("request", lambda request: requests.append(request.url))
    errors = []
    page.on("pageerror", lambda error: errors.append(str(error)))
    page.goto(url)
    picker = page.get_by_role("region", name="Мои GIF")
    expect(picker.get_by_text("Нет GIF")).to_be_visible()
    file_input = picker.locator('input[type="file"]')
    sample = {"name": "local-smile.gif", "mimeType": "image/gif", "buffer": gif(1)}
    file_input.set_input_files(sample)
    item = picker.get_by_role("button", name="local-smile.gif", exact=True)
    expect(item).to_be_visible()
    expect(item.locator("img")).to_have_attribute("src", re.compile(r"^blob:"))
    item.click()
    expect(page.locator("output")).to_have_text("local-smile.gif:image/gif")
    page.wait_for_function("window.qaCache.listLocalGifs(7).then(rows=>rows[0]?.uses===1)")
    page.reload()
    expect(item).to_be_visible()
    picker.get_by_role("searchbox").fill("missing")
    expect(picker.get_by_text("Нет GIF")).to_be_visible()
    picker.get_by_role("searchbox").fill("")
    expect(item).to_be_visible()
    page.get_by_role("button", name="Account 8").click()
    expect(picker.get_by_text("Нет GIF")).to_be_visible()
    expect(item).to_have_count(0)
    page.get_by_role("button", name="Account 7").click()
    expect(item).to_be_visible()
    file_input.set_input_files(sample)
    expect(item).to_have_count(1)
    # Validation rejects even a mislabeled input, without losing the cache.
    file_input.set_input_files({"name":"bad.gif", "mimeType":"image/gif", "buffer":b"not a GIF"})
    expect(picker.get_by_role("status")).to_be_visible()
    expect(item).to_have_count(1)

    # Real IDB storage; create distinct tiny GIFs to exercise bounded LFU eviction.
    result = page.evaluate("""
      async items=>{
        const c=window.qaCache;
        for (const [index,bytes] of items.entries()) {
          await c.importLocalGif(7,new File([new Uint8Array(bytes)],'item-'+index+'.gif',{type:'image/gif'}));
        }
        const rows=await c.listLocalGifs(7);
        const foreign=await c.selectLocalGif(8,rows[0].id);
        return {count:rows.length,first:rows[0].name,foreign:foreign===null};
      }
    """, [list(gif(index)) for index in range(2, 24)])
    assert result == {"count": 20, "first": "local-smile.gif", "foreign": True}, result
    page.reload()
    expect(item).to_be_visible()
    picker.get_by_role("button", name="Удалить local-smile.gif").click()
    expect(item).to_have_count(0)
    page.once("dialog", lambda dialog: dialog.accept())
    picker.get_by_role("button", name="Очистить", exact=True).click()
    expect(picker.get_by_text("Нет GIF")).to_be_visible()
    assert page.evaluate("window.qaCache.listLocalGifs(7).then(rows=>rows.length)") == 0
    assert not errors, errors
    assert all(r.startswith(("http://127.0.0.1:", "blob:http://127.0.0.1:")) for r in requests), requests
    page.close()


def main():
    with socket.socket() as sock:
        sock.bind(("127.0.0.1", 0))
        port = sock.getsockname()[1]
    with tempfile.TemporaryDirectory(prefix="gif-qa-", dir=FRONTEND) as folder:
        directory = Path(folder)
        (directory / "index.html").write_text(HTML)
        (directory / "fixture.jsx").write_text(JSX)
        url = f"http://127.0.0.1:{port}/{directory.name}/"
        process = subprocess.Popen(
            [str(FRONTEND / "node_modules/.bin/vite"), "--host", "127.0.0.1", "--port", str(port), "--strictPort"],
            cwd=FRONTEND, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL,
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
                    time.sleep(.1)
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
    print("PASS: local GIF picker/cache, persistence, validation, eviction, account isolation, zero external requests")


if __name__ == "__main__":
    main()
