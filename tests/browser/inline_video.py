"""Private videos load on demand, use real browser decoding, and retain download fallback."""
import os
from pathlib import Path

from playwright.sync_api import expect, sync_playwright

from tests.browser.support import account, api, call, cleanup_users, sign_in

FIXTURES = Path(__file__).resolve().parents[1] / "fixtures"


def upload(token, name, data, mime):
    return call("/media/files", token, files={"file": (name, data, mime)})


def ready(page, box):
    player = box.locator("video")
    expect(player).to_be_visible()
    player.evaluate("el => el.play().catch(() => {})")
    page.wait_for_function("() => [...document.querySelectorAll('video')].some(v=>v.readyState>=2 && v.currentTime>0)")
    assert player.evaluate("v => v.controls && v.playsInline && v.videoWidth === 128 && v.duration > 1")
    player.evaluate("v => {v.pause(); v.currentTime=1.25;}")
    player.evaluate("v => new Promise(resolve => v.seeking ? v.addEventListener('seeked',resolve,{once:true}) : resolve())")
    assert abs(player.evaluate("v => v.currentTime")-1.25) < .15
    return player.get_attribute("src")


def main():
    admin=call("/auth/login",json={"username":"admin","password":os.environ["ADMIN_PASSWORD"]})["access_token"]
    alice,a,_=account(admin)
    _,b,bid=account(admin)
    _,stranger,_=account(admin)
    cid=call("/chats/group",a,json={"name":"Private video QA","member_ids":[bid]})["id"]
    path=f"/chats/{cid}"
    mp4=(FIXTURES/"inline-video.mp4").read_bytes()
    webm=(FIXTURES/"inline-video.webm").read_bytes()
    media=upload(a,"sample.mp4",mp4,"video/mp4")
    root=call(path+"/messages",a,json={"content":"MP4 root","media_id":media["id"]})["id"]
    second=upload(a,"sample.webm",webm,"video/webm")
    reply=call(path+"/messages",a,json={"content":"WebM thread","media_id":second["id"],"thread_root_id":root})["id"]
    # Server intentionally accepts only a header check for opaque attachments.
    # An undecodable container must show the download fallback, not an unsafe embed.
    invalid=upload(a,"broken.mp4",b"\x00\x00\x00\x10ftyp"+b"bad!"*8,"video/mp4")
    broken=call(path+"/messages",a,json={"content":"Broken video","media_id":invalid["id"]})["id"]
    assert api.get(media["url"],headers={"Authorization":"Bearer "+stranger}).status_code in (403,404)
    response=api.get(media["url"],headers={"Authorization":"Bearer "+b})
    assert response.status_code==200 and response.content==mp4
    assert response.headers["content-type"].startswith("application/octet-stream")
    assert "attachment" in response.headers["content-disposition"]
    errors=[]
    try:
        with sync_playwright() as pw:
            browser=pw.chromium.launch(executable_path=os.getenv("CHROMIUM_PATH"))
            try:
                page=sign_in(browser,alice,errors)
                # Observe the actual URL lifecycle, not fetch(blob:) which CSP
                # may deny even while the object URL is still valid.
                page.evaluate("""() => {
                  const revoke=URL.revokeObjectURL.bind(URL);
                  window.__videoRevoked=[];
                  URL.revokeObjectURL=url=>{window.__videoRevoked.push(url);revoke(url);};
                }""")
                gets=[]
                page.on("request",lambda req: gets.append(req.url) if req.method=="GET" and req.url.endswith(".bin") and "/media/poster/" not in req.url else None)
                page.locator("aside").get_by_text("Private video QA",exact=True).click()
                row=page.locator(f'[data-msg-id="{root}"]')
                broken_row=page.locator(f'[data-msg-id="{broken}"]')
                expect(row.get_by_role("button",name="Воспроизвести видео sample.mp4")).to_be_visible()
                expect(row.locator("[data-video-card]")).to_have_count(1)
                expect(row.locator("[data-video-card] button")).to_have_count(2)
                expect(broken_row.get_by_role("button",name="Воспроизвести видео broken.mp4")).to_be_visible()
                assert not gets
                row.get_by_role("button",name="Воспроизвести видео sample.mp4").click()
                source=ready(page,row)
                assert source.startswith("blob:") and len(gets)==1, gets
                row.hover()
                row.get_by_title("Ответить в треде").click()
                panel=page.get_by_role("region",name="Треды")
                thread=panel.locator(f'[data-thread-message-id="{reply}"]')
                expect(thread.get_by_role("button",name="Воспроизвести видео sample.webm")).to_be_visible()
                expect(thread.locator("[data-video-card]")).to_have_count(1)
                expect(thread.locator("[data-video-card] button")).to_have_count(2)
                expect(thread.locator("[data-video-card]").get_by_role("button",name="Скачать sample.webm")).to_be_visible()
                assert len(gets)==1
                thread.get_by_role("button",name="Воспроизвести видео sample.webm").click()
                thread_source=ready(page,thread)
                expect(row.locator("video")).to_have_count(0)
                assert len(gets)==2
                assert page.evaluate("(url)=>window.__videoRevoked.includes(url)",source)
                page.set_viewport_size({"width":360,"height":780})
                rect=thread.locator("video").bounding_box()
                assert rect and rect["x"]>=0 and rect["x"]+rect["width"]<=361,rect
                directory=os.getenv("QA_STYLE_SCREENSHOTS")
                if directory:
                    Path(directory).mkdir(parents=True,exist_ok=True)
                    page.screenshot(path=str(Path(directory)/"inline-video-mobile.png"))
                panel.get_by_role("button",name="Закрыть треды").click()
                assert page.evaluate("(url)=>window.__videoRevoked.includes(url)",thread_source)
                page.set_viewport_size({"width":1280,"height":800})
                broken_row.get_by_role("button",name="Воспроизвести видео broken.mp4").click()
                expect(broken_row.get_by_role("alert")).to_be_visible()
                expect(broken_row.locator("video")).to_have_count(0)
                expect(broken_row.locator("[data-video-card]")).to_have_count(1)
                expect(broken_row.locator("[data-video-card]").get_by_role("button",name="Скачать broken.mp4")).to_be_visible()
                with page.expect_download() as downloaded:
                    row.get_by_role("button",name="Скачать sample.mp4").click()
                assert downloaded.value.suggested_filename=="sample.mp4"
                assert downloaded.value.path().read_bytes()==mp4
                assert not errors,errors
                print("PASS: MP4/WebM real decoding and seek, lazy/authenticated fetch, one active player, Blob revocation, mobile, undecodable fallback and original download")
            finally:
                browser.close()
    finally:
        api.delete(path,headers={"Authorization":"Bearer "+a})
        cleanup_users()


if __name__=="__main__":
    main()
