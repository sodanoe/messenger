"""A first frame is generated on upload or first owner playback, not fetched as video."""
import hashlib
import os
from pathlib import Path

from playwright.sync_api import expect, sync_playwright

from tests.browser.support import account, api, call, cleanup_users, sign_in

LONG_NAME="AQO"+"abcdefghij"*16+"LmN.mp4"
VIDEO=Path(__file__).resolve().parents[1]/"fixtures"/"inline-video.mp4"


def single_card(row, name, size, poster):
    card=row.locator("[data-video-card]")
    expect(card).to_have_count(1)
    play=card.get_by_role("button",name=f"Воспроизвести видео {name}")
    download=card.get_by_role("button",name=f"Скачать {name}")
    expect(play).to_have_attribute("data-has-poster",str(poster).lower())
    expect(download).to_be_visible()
    expect(row.get_by_role("button",name=f"Скачать {name}")).to_have_count(1)
    expect(card.locator("[data-video-name]")).to_have_attribute("title",name)
    display=card.locator("[data-video-name]")
    if name==LONG_NAME:
        expect(display).to_have_attribute("data-video-technical","true")
        expect(display).to_have_text("Видео")
    else:
        expect(display).to_have_attribute("data-video-technical","false")
        expect(display).to_have_text(name)
    expect(play.locator("small")).to_have_text(f"{size/1024:.1f} KB")
    assert card.evaluate("""el=> {
      const [play,download]=el.querySelectorAll('button');
      const [c,p,d]=[el,play,download].map(e=>e.getBoundingClientRect());
      const name=el.querySelector('[data-video-name]');
      const suffix=name.lastElementChild?.getBoundingClientRect();
      return play.parentElement===el && download.parentElement===el &&
        !play.contains(download) && d.bottom<=c.bottom+1 && Math.abs(p.bottom-d.bottom)<=1 &&
        (!suffix||suffix.right<=name.getBoundingClientRect().right+1) &&
        c.left>=0 && c.right<=innerWidth+1 && d.width>=40 && d.height>=40 &&
        document.documentElement.scrollWidth<=document.documentElement.clientWidth+1;
    }""")
    if name==LONG_NAME:
        assert card.locator("[data-video-name]").evaluate("el=>el.textContent==='Видео' && el.title.endsWith('LmN.mp4')")
    return play, download


def main():
    admin=call("/auth/login",json={"username":"admin","password":os.environ["ADMIN_PASSWORD"]})["access_token"]
    alice,a,_=account(admin)
    bob,b,bid=account(admin)
    cid=call("/chats/group",a,json={"name":"Poster QA","member_ids":[bid]})["id"]
    path=f"/chats/{cid}"
    # A legacy, already uploaded video has no poster initially.
    old=call("/media/files",a,files={"file":("old-video.webm",VIDEO.with_suffix(".webm").read_bytes(),"video/webm")})
    old_message=call(path+"/messages",a,json={"media_id":old["id"],"content":"Old video"})["id"]
    errors=[]
    try:
        with sync_playwright() as pw:
            browser=pw.chromium.launch(executable_path=os.getenv("CHROMIUM_PATH"))
            try:
                sender=sign_in(browser,alice,errors)
                peer=sign_in(browser,bob,errors)
                peer_video_gets=[]
                peer.on("request",lambda req:peer_video_gets.append(req.url) if req.method=="GET" and req.url.endswith(".bin") and "/media/poster/" not in req.url else None)
                for page in (sender,peer):
                    page.locator("aside").get_by_text("Poster QA",exact=True).click()
                old_row=sender.locator(f'[data-msg-id="{old_message}"]')
                old_button=old_row.get_by_role("button",name="Воспроизвести видео old-video.webm")
                single_card(old_row,"old-video.webm",VIDEO.with_suffix(".webm").stat().st_size,False)
                assert not peer_video_gets
                # Opening by the owner creates a poster without a second video download.
                with sender.expect_response(lambda r:r.request.method=="POST" and "/media/poster/" in r.url) as reply:
                    old_button.click()
                    expect(old_row.locator("video")).to_be_visible()
                assert reply.value.status==204
                old_row.get_by_role("button",name="Закрыть видео").click()
                expect(old_button).to_have_attribute("data-has-poster","true")
                # New videos derive the poster locally during upload.
                main=sender.locator('[data-composer="timeline"]')
                with sender.expect_response(lambda r:r.request.method=="POST" and "/media/poster/" in r.url) as uploaded:
                    main.locator('input[type="file"]').set_input_files(
                        {"name":LONG_NAME,"mimeType":"video/mp4","buffer":VIDEO.read_bytes()})
                assert uploaded.value.status==204
                main.locator("textarea").fill("Fresh upload")
                main.get_by_role("button",name="Отправить",exact=True).click()
                row=peer.locator("[data-msg-id]").filter(has_text="Fresh upload")
                button,download=single_card(row,LONG_NAME,VIDEO.stat().st_size,True)
                for width in (320,360,1280):
                    peer.set_viewport_size({"width":width,"height":800})
                    button.scroll_into_view_if_needed()
                    single_card(row,LONG_NAME,VIDEO.stat().st_size,True)
                image=row.locator("[data-video-card] img")
                image.evaluate("el=>el.decode()")
                assert image.evaluate("el=>el.naturalWidth===128 && el.naturalHeight===72")
                assert image.evaluate("""el=>{
                  const c=document.createElement('canvas');c.width=el.naturalWidth;c.height=el.naturalHeight;
                  const ctx=c.getContext('2d');ctx.drawImage(el,0,0);
                  const pixels=ctx.getImageData(0,0,c.width,c.height).data;
                  const colors=new Set();for(let i=0;i<pixels.length;i+=4)colors.add(`${pixels[i]}:${pixels[i+1]}:${pixels[i+2]}`);
                  return colors.size>10;
                }""")
                assert not peer_video_gets,peer_video_gets
                folder=os.getenv("QA_STYLE_SCREENSHOTS")
                if folder:
                    Path(folder).mkdir(parents=True,exist_ok=True)
                    peer.screenshot(path=str(Path(folder)/"video-poster-desktop.png"))
                # Separate keyboard download does not activate playback.
                download.focus()
                with peer.expect_download() as downloaded:
                    download.press("Enter")
                assert downloaded.value.suggested_filename==LONG_NAME
                assert hashlib.sha256(downloaded.value.path().read_bytes()).digest()==hashlib.sha256(VIDEO.read_bytes()).digest()
                expect(row.locator("video")).to_have_count(0)
                assert len(peer_video_gets)==1,peer_video_gets
                button.focus()
                button.press("Enter")
                expect(row.locator("video")).to_be_visible()
                assert len(peer_video_gets)==2,peer_video_gets
                row.get_by_role("button",name="Закрыть видео").click()
                expect(button).to_have_attribute("data-has-poster","true")
                assert not errors,errors
                print("PASS: one video card with first frame, legacy fallback, 320/360/desktop concise technical label, independent keyboard download SHA and zero automatic video requests")
            finally:
                browser.close()
    finally:
        api.delete(path,headers={"Authorization":"Bearer "+a})
        cleanup_users()


if __name__=="__main__":
    main()
