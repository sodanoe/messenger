"""A first frame is generated on upload or first owner playback, not fetched as video."""
import os
from pathlib import Path

from playwright.sync_api import expect, sync_playwright

from tests.browser.support import account, api, call, cleanup_users, sign_in

VIDEO=Path(__file__).resolve().parents[1]/"fixtures"/"inline-video.mp4"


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
                expect(old_button).to_have_attribute("data-has-poster","false")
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
                        {"name":"new-video.mp4","mimeType":"video/mp4","buffer":VIDEO.read_bytes()})
                assert uploaded.value.status==204
                main.locator("textarea").fill("Fresh upload")
                main.get_by_role("button",name="Отправить",exact=True).click()
                row=peer.locator("[data-msg-id]").filter(has_text="Fresh upload")
                button=row.get_by_role("button",name="Воспроизвести видео new-video.mp4")
                expect(button).to_have_attribute("data-has-poster","true")
                image=button.locator("img")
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
                button.click()
                expect(row.locator("video")).to_be_visible()
                assert len(peer_video_gets)==1,peer_video_gets
                row.get_by_role("button",name="Закрыть видео").click()
                expect(button).to_have_attribute("data-has-poster","true")
                assert not errors,errors
                print("PASS: real first frame from browser upload and existing owner playback, separate authorized poster, zero automatic video requests")
            finally:
                browser.close()
    finally:
        api.delete(path,headers={"Authorization":"Bearer "+a})
        cleanup_users()


if __name__=="__main__":
    main()
