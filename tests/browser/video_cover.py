"""Keep authorized decoded video posters visible through download and native frame delivery."""
import os

from playwright.sync_api import expect, sync_playwright

from tests.browser.support import WEB, account, api, call, cleanup_users, message_action, user_password
from tests.browser.video_layout import upload
from tests.local.guard import require_local_qa


def stable_cover(card, initial):
    expect(card).to_have_attribute("data-poster-visible", "true")
    poster = card.locator("img")
    expect(poster).to_be_visible()
    assert poster.evaluate("img=>img.__qaOriginal&&img.complete&&img.naturalWidth===144")
    rect = card.bounding_box()
    assert abs(rect["height"] - initial["height"]) < 2, (rect, initial)
    assert abs(rect["width"] - initial["width"]) < 2, (rect, initial)


def mark_original(card):
    poster = card.locator("img")
    expect(poster).to_be_visible()
    poster.evaluate("async img=>{await img.decode();img.__qaOriginal=true}")
    return card.bounding_box()


def delayed_fetch(page, url):
    page.evaluate("""path=>{
      window.qaHold={started:false,received:false,aborted:false,release:null,status:null};
      const fetch=window.fetch;
      window.fetch=function(url,options){
        if(new URL(String(url),location.href).pathname.endsWith(path)&&options?.method==='GET'){
          window.fetch=fetch;
          const state=window.qaHold;state.started=true;
          return fetch.call(this,url,options).then(response=>new Promise((resolve,reject)=>{
            state.received=true;state.status=response.status;
            const abort=()=>{state.aborted=true;reject(new DOMException('QA cancelled','AbortError'));};
            if(options.signal.aborted){abort();return;}
            options.signal.addEventListener('abort',abort,{once:true});
            state.release=()=>{options.signal.removeEventListener('abort',abort);resolve(response);};
          }));
        }
        return fetch.call(this,url,options);
      };
    }""",url)


def hold_native_frame(page):
    # Hold delivery of the actual native compositor callback, never invent a
    # frame or alter the decoder. A test releases the real observed frame.
    page.evaluate("""()=>{
      const proto=HTMLVideoElement.prototype,original=proto.requestVideoFrameCallback;
      if(!original)throw Error('native frame callback unavailable');
      window.qaFrame={observed:false,release:null};
      proto.requestVideoFrameCallback=function(callback){
        proto.requestVideoFrameCallback=original;
        return original.call(this,(now,metadata)=>{
          window.qaFrame.observed=true;
          window.qaFrame.release=()=>callback(now,metadata);
        });
      };
    }""")


def test_card(page, card, item, gets, mobile=False):
    initial=mark_original(card)
    play=card.get_by_role("button",name="Воспроизвести видео "+item["name"],exact=False)
    assert not card.locator("video").count()
    before=len(gets)
    delayed_fetch(page,item["url"])
    if mobile:
        play.tap()
    else:
        play.focus()
        play.press("Enter")
    page.wait_for_function("qaHold.received && qaHold.status===200")
    stable_cover(card,initial)
    expect(card.get_by_role("status")).to_be_visible()
    cancel=card.get_by_role("button",name="Отменить загрузку видео",exact=False)
    expect(cancel).to_be_visible()
    if not mobile:
        expect(cancel).to_be_focused()
        cancel.press("Enter")
        expect(play).to_be_focused()
    else:
        cancel.tap()
    page.wait_for_function("qaHold.aborted")
    stable_cover(card,initial)
    expect(card.locator("video")).to_have_count(0)
    assert len(gets)==before+1

    delayed_fetch(page,item["url"])
    hold_native_frame(page)
    if mobile:
        play.tap()
    else:
        play.press("Enter")
    page.wait_for_function("qaHold.received && qaHold.status===200")
    stable_cover(card,initial)
    page.evaluate("qaHold.release()")
    video=card.locator("video")
    expect(video).to_have_count(1)
    page.wait_for_function("qaFrame.observed")
    stable_cover(card,initial)
    expect(card.get_by_role("status")).to_be_visible()
    page.evaluate("qaFrame.release()")
    expect(card).to_have_attribute("data-poster-visible","false")
    expect(video).to_be_visible()
    page.wait_for_function("()=>[...document.querySelectorAll('video')].some(v=>v.readyState>=2&&v.currentTime>0)")
    assert abs(card.bounding_box()["height"]-initial["height"])<2
    source=video.get_attribute("src")
    detached=video.element_handle()
    close=card.get_by_role("button",name="Закрыть видео",exact=False)
    close.tap() if mobile else close.press("Enter")
    expect(video).to_have_count(0)
    stable_cover(card,initial)
    assert detached.evaluate("v=>v.paused&&!v.hasAttribute('src')&&!v.isConnected")
    assert page.evaluate("(url)=>qaRevoked.includes(url)",source)
    assert len(gets)==before+2
    # Cancel after native callback registration and decoded frame, before the
    # callback reaches React. Delayed callback may never revive the lease.
    hold_native_frame(page)
    play.tap() if mobile else play.press("Enter")
    page.wait_for_function("qaFrame.observed")
    stable_cover(card,initial)
    stale_source=video.get_attribute("src")
    cancel.tap() if mobile else cancel.press("Enter")
    expect(video).to_have_count(0)
    page.evaluate("qaFrame.release()")
    stable_cover(card,initial)
    assert page.evaluate("(url)=>qaRevoked.includes(url)",stale_source)
    assert len(gets)==before+3
    print("PASS poster node, stable layout through actual GET/cancel and native frame; close/reopen, stale callback revoke",flush=True)


def error_retry_and_fallback(page,card,item,gets,mobile):
    initial=mark_original(card)
    before=len(gets)
    play=card.get_by_role("button",name="Воспроизвести видео "+item["name"],exact=False)
    # A one-shot HTTP error, not a server defect or a mutated media fixture.
    pattern="**"+item["url"]
    def simulated_error(route):
        route.fulfill(status=503,content_type="application/json",body='{"detail":"QA simulated media failure"}')
    page.route(pattern,simulated_error,times=1)
    rect=card.locator("img").bounding_box()
    if mobile:
        page.touchscreen.tap(rect["x"]+rect["width"]/2,rect["y"]+rect["height"]/2)
    else:
        page.mouse.click(rect["x"]+rect["width"]/2,rect["y"]+rect["height"]/2)
    expect(card.get_by_role("alert")).to_be_visible()
    expect(card).to_have_attribute("data-poster-visible","true")
    expect(card.locator("img")).to_be_visible()
    assert card.locator("img").evaluate("img=>img.__qaOriginal&&img.complete")
    expect(card.locator("video")).to_have_count(0)
    assert len(gets)==before+1
    # Exercise the genuine fallback on a browser with the compositor callback
    # intentionally unavailable. The real decoder supplies a frame.
    page.evaluate("""()=>{
      const proto=HTMLVideoElement.prototype;
      window.qaNativeFrame=proto.requestVideoFrameCallback;
      proto.requestVideoFrameCallback=undefined;
    }""")
    try:
        play.tap() if mobile else play.press("Enter")
        expect(card.get_by_role("alert")).to_have_count(0)
        expect(card).to_have_attribute("data-poster-visible","false")
        video=card.locator("video")
        assert video.evaluate("v=>v.readyState>=2&&v.videoWidth===144")
        assert abs(card.bounding_box()["height"]-initial["height"])<2
        close=card.get_by_role("button",name="Закрыть видео",exact=False)
        close.tap() if mobile else close.press("Enter")
        stable_cover(card,initial)
        assert len(gets)==before+2
    finally:
        page.evaluate("()=>{HTMLVideoElement.prototype.requestVideoFrameCallback=qaNativeFrame;}")
    print("PASS simulated HTTP 503 with intact poster; native pixel hit; actual retry, decoded-data fallback",flush=True)


def main():
    require_local_qa(os.environ)
    admin=call("/auth/login",json={"username":"admin","password":os.environ["ADMIN_PASSWORD"]})["access_token"]
    user,viewer,_=account(admin)
    _,owner,oid=account(admin)
    _,outsider,_=account(admin)
    cid=call("/chats/group",viewer,json={"name":"Cover transition QA","member_ids":[oid]})["id"]
    path=f"/chats/{cid}"
    try:
        main_item=upload(path,owner,viewer,outsider,"portrait","mp4",False)
        rich=call("/capabilities",admin,"GET")["rich_v1_write_enabled"]
        thread_item=upload(path,owner,viewer,outsider,"portrait","mp4",rich,main_item["id"])
        with sync_playwright() as pw:
            browser=pw.chromium.launch(executable_path=os.getenv("CHROMIUM_PATH"))
            try:
                for mobile in (False,True):
                    page=browser.new_page(viewport={"width":360,"height":780} if mobile else {"width":1280,"height":900},
                                          is_mobile=mobile,has_touch=mobile)
                    page.set_default_timeout(12000)
                    errors=[]
                    gets=[]
                    page.on("pageerror",lambda e:errors.append(str(e)))
                    page.on("request",lambda req:gets.append(req.url) if req.method=="GET" and req.url.endswith(".bin") and "/media/poster/" not in req.url else None)
                    page.goto(WEB)
                    page.get_by_placeholder("admin").fill(user)
                    page.locator('input[type="password"]').fill(user_password)
                    page.get_by_role("button",name="Войти",exact=True).click()
                    expect(page.get_by_title("Профиль",exact=True)).to_be_visible()
                    page.evaluate("""()=>{const revoke=URL.revokeObjectURL.bind(URL);window.qaRevoked=[];URL.revokeObjectURL=url=>{qaRevoked.push(url);revoke(url);};}""")
                    page.locator("aside").get_by_text("Cover transition QA",exact=True).click()
                    row=page.locator(f'[data-msg-id="{main_item["id"]}"]')
                    main_card=row.locator("[data-video-card]")
                    expect(main_card).to_have_attribute("data-poster-visible","true")
                    assert not gets
                    test_card(page,main_card,main_item,gets,mobile)
                    message_action(page,row,"Ответить в треде").click()
                    panel=page.get_by_role("region",name="Треды")
                    thread=panel.locator(f'[data-thread-message-id="{thread_item["id"]}"] [data-video-card]')
                    expect(thread).to_have_attribute("data-poster-visible","true")
                    test_card(page,thread,thread_item,gets,mobile)
                    error_retry_and_fallback(page,thread,thread_item,gets,mobile)
                    assert not errors,errors
                    page.close()
                    print("PASS", "mobile touch" if mobile else "desktop keyboard", "main and thread",flush=True)
            finally:
                browser.close()
    finally:
        api.delete(path,headers={"Authorization":"Bearer "+viewer})
        cleanup_users()


if __name__=="__main__":
    main()
