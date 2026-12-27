"""Private intrinsic video geometry, readable names, actual playback and message layout."""
import base64
import hashlib
import os
from pathlib import Path
from uuid import uuid4

from playwright.sync_api import Error as PlaywrightError, expect, sync_playwright

from tests.browser.appearance_accents import ACCENTS, verify_colors
from tests.browser.profile_navigation import audit
from tests.browser.support import WEB, account, api, call, cleanup_users, user_password
from tests.local.guard import require_local_qa

FIXTURES=Path(__file__).resolve().parents[1]/"fixtures"
SHAPES={"portrait":(144,256),"landscape":(256,144),"square":(192,192),"legacy":(160,90)}
TECH="AQMBgBhSgoX7FQ3dsAhs5diTE6m_Bptg51pzDGhDldQlQfzbKPX7i5PV64MNA8aL7ZgkksL1fCDrJyAQ1NtViLmDV_kNCGv"
HUMAN="Отчёт о поездке в красивый парк — осмысленное длинное название видео"


def shot(page,label,name):
    if directory:=os.getenv("MESSENGER_QA_RESULTS"):
        page.screenshot(path=str(Path(directory)/f"video-layout-{label}-{name}.png"),scale="css")


def fixture(shape,ext):
    return FIXTURES/f"video-layout-{shape}.{ext}"


def mime(ext):
    return "video/mp4" if ext=="mp4" else "video/webm"


def probe_codec(page,ext):
    # Test-only decoding of an original local synthetic clip, not an app
    # network preview. Detect the real engine codec, not just UA claims.
    data=base64.b64encode(fixture("portrait",ext).read_bytes()).decode()
    return page.evaluate("""async ({data,type})=>{
      const bytes=Uint8Array.from(atob(data),c=>c.charCodeAt(0));
      const v=document.createElement('video');v.muted=true;v.playsInline=true;v.preload='auto';
      const url=URL.createObjectURL(new Blob([bytes],{type}));
      try{return await new Promise(resolve=>{
        const finish=value=>{clearTimeout(timer);resolve(value);};
        const timer=setTimeout(()=>finish(false),4000);
        v.addEventListener('loadeddata',()=>finish(v.videoWidth===144&&v.videoHeight===256),{once:true});
        v.addEventListener('error',()=>finish(false),{once:true});v.src=url;
      });}finally{v.removeAttribute('src');v.load();URL.revokeObjectURL(url);}
    }""",{"data":data,"type":mime(ext)})


def send(path,token,text,rich=False,**fields):
    if rich:
        return call(path+"/messages/rich",token,json={"content_format":"rich-v1","rich_content":{
            "blocks":[{"type":"paragraph","runs":[{"text":text,"marks":[{"type":"bold"}]}]}]},
            "client_id":str(uuid4()),**fields})["id"]
    return call(path+"/messages",token,json={"content":text,**fields})["id"]


def upload(path,owner,viewer,outsider,shape,ext,rich,thread_root=None):
    raw=fixture(shape,ext).read_bytes()
    stem=TECH if shape=="portrait" else (HUMAN if shape=="square" else shape)
    name=stem+"."+ext
    media=call("/media/files",owner,files={"file":(name,raw,mime(ext))})
    poster="/media/poster/"+media["url"].removeprefix("/media/")
    if shape!="legacy":
        source=FIXTURES/f"video-layout-{shape}{'-webm' if ext=='webm' else ''}.jpg"
        call(poster,owner,files={"file":("poster.jpg",source.read_bytes(),"image/jpeg")})
    fields={"media_id":media["id"]}
    if thread_root is not None:
        fields["thread_root_id"]=thread_root
    mid=send(path,owner,f"{'thread' if thread_root else 'main'} {shape}",rich,**fields)
    authorized=api.get(poster,headers={"Authorization":"Bearer "+viewer})
    if shape=="legacy":
        assert authorized.status_code==404,authorized.status_code
    else:
        assert authorized.status_code==200 and authorized.headers["content-type"]=="image/jpeg" and 0<len(authorized.content)<=65536
    for private_path in (poster,media["url"]):
        denied=api.get(private_path,headers={"Authorization":"Bearer "+outsider})
        assert denied.status_code in (403,404),denied.status_code
    return {"id":mid,"name":name,"shape":shape,"url":media["url"],"raw":raw,"rich":rich}


def reveal_main(scope,mid,prefer_bottom=False):
    row=scope.locator(f'[data-msg-id="{mid}"]')
    # Resolve the current virtual row inside each animation-frame poll. A
    # cached ElementHandle may be recycled while image heights/tail offsets
    # reconcile. Use the same wheel-intent path as the existing history gate.
    scope.page.wait_for_function("""async ({id,bottom})=>{
      const box=document.querySelector('[data-message-scroll]');
      if(!box||!(Number(box.dataset.loaded)>0))return false;
      const find=()=>box.querySelector(`[data-msg-id="${id}"]`);
      const visible=row=>{
        if(!row||!row.isConnected)return false;
        const r=row.getBoundingClientRect(),b=box.getBoundingClientRect();
        return r.top>=b.top-2&&r.top<=b.bottom-30;
      };
      const row=find();
      if(!visible(row)){
        const delta=row?row.getBoundingClientRect().top-box.getBoundingClientRect().top-4:(bottom?10000:-10000);
        box.dispatchEvent(new WheelEvent('wheel',{deltaY:delta,bubbles:true}));
        if(row)box.scrollTop+=delta;
        else box.scrollTop=bottom?box.scrollHeight:0;
        return false;
      }
      await new Promise(resolve=>requestAnimationFrame(resolve));
      return visible(find());
    }""",arg={"id":mid,"bottom":prefer_bottom})
    expect(row).to_be_visible()
    return row


def card_of(scope,item,thread=False):
    if thread:
        row=scope.locator(f'[data-thread-message-id="{item["id"]}"]')
        row.scroll_into_view_if_needed()
        expect(row).to_be_visible()
    else:
        row=reveal_main(scope,item["id"],item["shape"]=="legacy")
    card=row.locator("[data-video-card]")
    expect(card).to_have_count(1)
    if item["rich"]:
        expect(row.locator("[data-rich-content]")).to_be_visible()
    return row,card


def check_bounds(media,card,shape):
    width,height=SHAPES[shape]
    result=media.evaluate("""el=>{
      const r=el.getBoundingClientRect(),card=el.closest('[data-video-card]').getBoundingClientRect();
      return {x:r.x,width:r.width,height:r.height,card:card.width,ratio:r.width/r.height,fit:getComputedStyle(el).objectFit,
        viewport:document.documentElement.clientWidth,scroll:document.documentElement.scrollWidth,
        intrinsic:[el.naturalWidth||el.videoWidth,el.naturalHeight||el.videoHeight]};
    }""")
    assert result["intrinsic"]==[width,height],result
    assert 0<result["width"]<=480.5 and 0<result["height"]<=360.5,result
    assert abs(result["ratio"]-width/height)<.02,result
    assert 0<=result["x"] and result["x"]+result["width"]<=result["viewport"]+1 and result["scroll"]<=result["viewport"]+1,result
    assert abs(result["card"]-result["width"])<=3,result
    assert result["fit"]=="contain",result
    assert card.evaluate("el=>el.querySelector('[data-video-name]').getBoundingClientRect().right<=el.lastElementChild.getBoundingClientRect().left+1")
    return result


def footer_name(item,locale):
    size=f'{len(item["raw"])/1024:.1f} KB'
    return ("Видео" if locale=="ru" else "Video")+" · "+size if item["shape"]=="portrait" else item["name"]+" "+size


def play_name(item,locale):
    prefix=("Воспроизвести видео " if locale=="ru" else "Play video ")+item["name"]
    return prefix+" — "+footer_name(item,locale) if item["shape"]=="portrait" else ("Воспроизвести видео " if locale=="ru" else "Play video ")+footer_name(item,locale)


def control_name(item,locale,action):
    return action+" — "+footer_name(item,locale)+(f' ({item["name"]})' if item["shape"]=="portrait" else '')


def inspect_poster(row,card,item,locale="ru"):
    name=item["name"]
    play=card.get_by_role("button",name=play_name(item,locale),exact=True)
    download=card.get_by_role("button",name=("Скачать " if locale=="ru" else "Download ")+name,exact=True)
    expect(play).to_be_visible()
    expect(download).to_be_visible()
    expect(download).to_have_count(1)
    expect(card.locator("button")).to_have_count(2)
    expect(card.locator("[data-video-name]")).to_have_attribute("title",name)
    if item["shape"]=="portrait":
        expect(card.locator("[data-video-name]")).to_have_text("Видео" if locale=="ru" else "Video")
        expect(card.locator("[data-video-name]")).to_have_attribute("data-video-technical","true")
    else:
        expect(card.locator("[data-video-name]")).to_have_text(name)
        expect(card.locator("[data-video-name]")).to_have_attribute("data-video-technical","false")
        assert card.locator("[data-video-name]").evaluate("""el=>{
          const end=el.lastElementChild.getBoundingClientRect();return end.right<=el.getBoundingClientRect().right+1;
        }""")
    expect(card.locator("video")).to_have_count(0)
    if item["shape"]=="legacy":
        expect(play).to_have_attribute("data-has-poster","false")
        expect(card.locator("img")).to_have_count(0)
    else:
        expect(play).to_have_attribute("data-has-poster","true")
        img=card.locator("img")
        expect(img).to_be_visible()
        img.evaluate("el=>el.decode()")
        check_bounds(img,card,item["shape"])
        assert img.evaluate("el=>el.getBoundingClientRect().bottom<=el.closest('[data-video-card]').querySelector('button[data-has-poster]').getBoundingClientRect().top+1")
    return play,download


def play_close(page,row,card,item,play,gets,codec_supported,locale="ru"):
    assert codec_supported,"The three tested native video shapes must actually decode"
    row.evaluate("el=>el.__qaVideoIdentity=true")
    card_height=card.bounding_box()["height"]
    attempts=2 if item["shape"]=="legacy" else 1
    for attempt in range(attempts):
        before=len(gets)
        errors_before=page.evaluate("qaMediaErrors.length")
        play.focus()
        play.press("Enter")
        args={"id":item["id"],"errors":errors_before}
        # A decoder may report a real error immediately after creating the
        # element. Never confuse that explicit fallback with a ready player.
        appeared=page.wait_for_function("""({id,errors})=>{
          const row=document.querySelector(`[data-msg-id="${id}"],[data-thread-message-id="${id}"]`);
          const card=row?.querySelector('[data-video-card]');
          if(card?.querySelector('[role="alert"]')&&qaMediaErrors.length>errors)return 'error';
          if(card?.querySelector('video'))return 'video';
          return false;
        }""",arg=args).json_value()
        player=card.locator("video")
        if appeared=="video":
            # The normal explicit play action remains in the real app. This
            # test also requests native playback to verify actual media time.
            try:
                player.evaluate("v=>v.play().catch(()=>{})")
            except PlaywrightError:
                if not card.get_by_role("alert").count():
                    raise
        outcome=page.wait_for_function("""({id,errors})=>{
          const row=document.querySelector(`[data-msg-id="${id}"],[data-thread-message-id="${id}"]`);
          const card=row?.querySelector('[data-video-card]'),v=card?.querySelector('video');
          if(card?.querySelector('[role="alert"]')&&qaMediaErrors.length>errors)return 'error';
          if(v?.readyState>=2&&v.currentTime>0)return 'playing';
          return false;
        }""",arg=args,timeout=12000).json_value()
        assert len(gets)==before+1,gets
        assert row.evaluate("el=>el.__qaVideoIdentity===true")
        if outcome=="error":
            native_error=page.evaluate("qaMediaErrors.at(-1)")
            assert item["shape"]=="legacy",(item["shape"],native_error)
            assert native_error["code"] in (1,2,3,4),native_error
            expect(card.get_by_role("alert")).to_contain_text("Видео не поддерживается браузером" if locale=="ru" else "Your browser cannot play this video")
            expect(player).to_have_count(0)
            play,down=inspect_poster(row,card,item,locale)
            print(f"  legacy native MediaError {native_error}; attempt {attempt+1}, exact one GET and visible fallback",flush=True)
            if attempt+1<attempts:
                # One deliberate user retry, never an automatic fetch.
                continue
            download_exact(page,down,item,gets)
            expect(card.get_by_role("alert")).to_be_visible()
            assert row.evaluate("el=>el.__qaVideoIdentity===true")
            print("  legacy native decoder fallback: original filename and SHA download verified",flush=True)
            return False
        expect(card).to_have_attribute("data-poster-visible","false")
        native=player.evaluate("v=>({controls:v.controls,inline:v.hasAttribute('playsinline'),duration:v.duration,time:v.currentTime})")
        # Firefox desktop does not expose a playsInline IDL property; the
        # actual inline HTML attribute is present in all engines.
        assert native["controls"] and native["inline"] and native["duration"]>1 and native["time"]>0,native
        expect(card).to_have_attribute("data-media-ratio","true")
        actual=check_bounds(player,card,item["shape"])
        print(f"  {item['shape']} player intrinsic={actual['intrinsic']} media={actual['width']:.1f}×{actual['height']:.1f} card={actual['card']:.1f}",flush=True)
        blob=player.get_attribute("src")
        assert blob.startswith("blob:")
        detached=player.element_handle()
        assert detached is not None
        if item["shape"]!="legacy":
            assert abs(card.bounding_box()["height"]-card_height)<3,(card.bounding_box(),card_height)
        close=card.get_by_role("button",name=control_name(item,locale,"Закрыть видео" if locale=="ru" else "Close video"),exact=True)
        audit(page,card)
        close.focus()
        close.press("Enter")
        expect(play).to_be_focused()
        expect(player).to_have_count(0)
        disposed=detached.evaluate("v=>({src:v.getAttribute('src'),paused:v.paused,connected:v.isConnected})")
        assert disposed=={"src":None,"paused":True,"connected":False},disposed
        assert page.evaluate("(url)=>window.qaRevoked.includes(url)",blob)
        expect(row).to_be_visible()
        assert row.evaluate("el=>el.__qaVideoIdentity===true")
        assert len(gets)==before+1,gets
        inspect_poster(row,card,item,locale)
        if item["shape"]=="legacy" and attempt:
            print("  legacy deliberate retry played actual video",flush=True)
        return True
    raise AssertionError("Unexpected video attempt state")


def download_exact(page,button,item,gets):
    before=len(gets)
    button.focus()
    with page.expect_download() as downloaded:
        button.press("Enter")
    assert downloaded.value.suggested_filename==item["name"]
    assert hashlib.sha256(downloaded.value.path().read_bytes()).digest()==hashlib.sha256(item["raw"]).digest()
    assert len(gets)==before+1,gets


def simulate_cancel(page,card,item,play,gets):
    before=len(gets)
    page.evaluate("""path=>{
      const original=window.fetch;window.qaVideoCancel={started:false,aborted:false};
      window.fetch=function(url,options){
        if(new URL(String(url),location.href).pathname.endsWith(path)&&options?.method==='GET'){
          window.fetch=original;window.qaVideoCancel.started=true;
          return new Promise((resolve,reject)=>{
            options.signal.addEventListener('abort',()=>{
              window.qaVideoCancel.aborted=true;reject(new DOMException('QA cancelled','AbortError'));
            },{once:true});
          });
        }
        return original.call(this,url,options);
      };
    }""",item["url"])
    play.focus()
    play.press("Enter")
    cancel=card.get_by_role("button",name=control_name(item,"ru","Отменить загрузку видео"),exact=True)
    expect(cancel).to_be_visible()
    cancel.press("Enter")
    expect(play).to_be_focused()
    assert page.evaluate("qaVideoCancel.started&&qaVideoCancel.aborted")
    assert len(gets)==before


def receipt_geometry(row,content):
    text=row.locator('[class*="_text_"]').first
    receipt=row.locator('[data-read]')
    expect(receipt).to_be_visible()
    assert text.evaluate("el=>!el.querySelector('[data-read]')")
    result=row.evaluate("""el=>{
      const text=el.querySelector('[class*="_text_"]'),receipt=el.querySelector('[data-read]');
      const range=document.createRange();range.selectNodeContents(text);
      const a=range.getBoundingClientRect(),b=receipt.getBoundingClientRect();
      return {text:range.toString(),gap:b.x-a.right,nearY:Math.abs(b.bottom-a.bottom),right:b.right,viewport:document.documentElement.clientWidth};
    }""")
    assert result["text"]==content and 0<=result["gap"]<=12 and result["nearY"]<=12 and result["right"]<=result["viewport"],result


def mention_contrast(row):
    result=row.evaluate("""el=>{
      const span=el.querySelector('[data-mention]'),canvas=document.createElement('canvas');
      canvas.width=canvas.height=1;const ctx=canvas.getContext('2d',{willReadFrequently:true});
      const pixel=(...colors)=>{ctx.clearRect(0,0,1,1);for(const color of colors){ctx.fillStyle=color;ctx.fillRect(0,0,1,1);}
        return [...ctx.getImageData(0,0,1,1).data].slice(0,3);};
      const l=rgb=>rgb.map(v=>v/255).map(v=>v<=.04045?v/12.92:((v+.055)/1.055)**2.4).reduce((s,v,i)=>s+v*[.2126,.7152,.0722][i],0);
      const style=getComputedStyle(span),bg=l(pixel(getComputedStyle(el).backgroundColor,style.backgroundColor)),fg=l(pixel(style.color));
      return {ratio:(Math.max(bg,fg)+.05)/(Math.min(bg,fg)+.05),weight:style.fontWeight};
    }""")
    assert result["ratio"]>=4.5 and int(result["weight"])>=600,result


def open_chat(page,peer,locale="ru"):
    page.locator("aside").get_by_text(peer,exact=True).click()
    expect(page.locator('[data-composer="timeline"]')).to_be_visible()
    # The chat-open tail request is asynchronous. Stabilize the actual
    # loaded tail before issuing an intentional scroll to earlier media.
    page.wait_for_function("""()=>{
      const box=document.querySelector('[data-message-scroll]');
      return box?.dataset.loaded>0&&box.scrollHeight-box.clientHeight-box.scrollTop<2;
    }""")
    page.evaluate("()=>new Promise(resolve=>requestAnimationFrame(()=>requestAnimationFrame(resolve)))")


def open_settings(page,peer):
    if page.evaluate("matchMedia('(max-width:767px)').matches"):
        page.locator(".chat-area").get_by_role("button",name="Назад к чатам",exact=True).click()
    page.locator('[data-profile-menu]').click()
    page.locator('[data-profile-section="settings"]').click()
    root=page.locator('aside[data-profile-screen="settings"]')
    expect(root).to_be_visible()
    return root


def profile(browser,user,a,peer,b,bid,outsider,rich,label,params,all_accents):
    page=browser.new_page(**params)
    page.set_default_timeout(12000)
    errors=[]
    gets=[]
    deletions=[]
    page.on("pageerror",lambda e:errors.append(str(e)))
    page.on("request",lambda r:gets.append(r.url) if r.method=="GET" and r.url.endswith(".bin") and "/media/poster/" not in r.url else None)
    page.on("request",lambda r:deletions.append(r.url) if r.method=="DELETE" and "/messages/" in r.url else None)
    # Keep poster ACL assertions and test content on a disposable direct chat.
    call("/contacts",a,json={"username":peer})
    cid=call("/chats/direct",a,json={"user_id":bid})["id"]
    path=f"/chats/{cid}"
    try:
        # Probe both real codecs without network playback or app data.
        ext=next((codec for codec in ("mp4","webm") if probe_codec(page,codec)),None)
        assert ext is not None,f"{label}: neither native synthetic codec decoded"
        codec_supported=True
        print(f"{label}: actual codec probe {ext} supported={codec_supported}, rich={rich}",flush=True)
        main=[upload(path,b,a,outsider,shape,ext,rich and i%2==0) for i,shape in enumerate(("portrait","landscape","square"))]
        legacy=upload(path,b,a,outsider,"legacy",ext,False)
        root=send(path,b,"Thread video root",rich)
        thread=[upload(path,b,a,outsider,shape,ext,rich and i%2==1,root) for i,shape in enumerate(("portrait","landscape","square"))]
        short="Short receipt"
        short_id=send(path,a,short,rich)
        long_text="A long message ending with intact text. "*16
        long_id=send(path,a,long_text.rstrip(),False)
        mention_id=send(path,b,"@"+user+" actual mention",rich)
        continuation=send(path,b,"Peer continuation",False)

        page.goto(WEB)
        page.get_by_placeholder("admin").fill(user)
        page.locator('input[type=password]').fill(user_password)
        page.get_by_role("button",name="Войти",exact=True).click()
        expect(page.locator('[data-profile-menu]')).to_be_visible()
        page.evaluate("""()=>{const original=URL.revokeObjectURL.bind(URL);window.qaRevoked=[];
          URL.revokeObjectURL=url=>{qaRevoked.push(url);original(url);};
          window.qaMediaErrors=[];document.addEventListener('error',event=>{
            if(event.target instanceof HTMLVideoElement&&event.target.getAttribute('src')?.startsWith('blob:')&&event.target.error){
              qaMediaErrors.push({code:event.target.error.code,message:event.target.error.message||''});
            }
          },true);}""")
        open_chat(page,peer)
        axe=Path(os.environ["QA_VISUAL_AXE"])
        assert axe.is_file(),"Pinned axe required"
        page.add_script_tag(path=str(axe))
        chat=page.locator(".chat-area")
        reveal_main(chat,main[0]["id"])
        expect(chat.get_by_text("Сегодня",exact=True).first).to_be_visible()
        receipt=reveal_main(chat,short_id,True)
        expect(receipt.locator('[data-read]')).to_have_attribute("data-read","false")
        receipt_geometry(receipt,short)
        call(path+"/read",b,json={"message_id":long_id,"manual_unread_token":None})
        expect(receipt.locator('[data-read]')).to_have_attribute("data-read","true")
        receipt_geometry(receipt,short)
        audit(page,receipt)
        shot(page,label,"receipt")
        continuation_own=reveal_main(chat,long_id,True)
        expect(receipt).to_be_visible()
        expect(continuation_own).to_have_attribute("data-sender-group-start","false")
        # Measure both neighbors in the same frame; poster decode may shift
        # the virtual list between independent driver bounding-box calls.
        gap=receipt.evaluate("""(el,id)=>{
          const a=el.getBoundingClientRect(),b=document.querySelector(`[data-msg-id="${id}"]`).getBoundingClientRect();
          return b.top-a.bottom;
        }""",long_id)
        assert abs(gap)<=1,gap
        expect(continuation_own.locator('[class*="_text_"]').first).to_have_text(long_text.rstrip())
        assert continuation_own.evaluate("""el=>{
          const text=el.querySelector('[class*="_text_"]'),receipt=el.querySelector('[data-read]');
          const t=text.getBoundingClientRect(),r=receipt.getBoundingClientRect();
          return t.right<=r.left+1&&r.right<=document.documentElement.clientWidth&&!text.contains(receipt);
        }""")
        shot(page,label,"receipt-continuation")

        # Actual poster dimensions for all shapes, before any full video GET.
        for item in main:
            row,card=card_of(chat,item)
            inspect_poster(row,card,item)
            audit(page,card)
            shot(page,label,"ru-main-"+item["shape"])
        row,card=card_of(chat,legacy)
        inspect_poster(row,card,legacy)
        assert not gets,gets
        # Exact cancel of a held fetch (test fixture); real checks follow.
        row,card=card_of(chat,main[0])
        play,down=inspect_poster(row,card,main[0])
        simulate_cancel(page,card,main[0],play,gets)
        legacy_played=False
        for item in main+[legacy]:
            row,card=card_of(chat,item)
            play,down=inspect_poster(row,card,item)
            played=play_close(page,row,card,item,play,gets,codec_supported)
            if item is legacy:
                legacy_played=played
            else:
                assert played
            if item is main[0]:
                download_exact(page,down,item,gets)
        # One real thread and the same three aspect ratios, not a separate
        # attachment implementation or a reused desktop-only component.
        root_row=reveal_main(chat,root,True)
        root_row.get_by_title("Ответить в треде",exact=True).click()
        panel=page.get_by_role("region",name="Треды")
        expect(panel).to_be_visible()
        before=len(gets)
        for item in thread:
            row,card=card_of(panel,item,True)
            inspect_poster(row,card,item)
            audit(page,card)
            shot(page,label,"ru-thread-"+item["shape"])
        assert len(gets)==before
        for item in thread:
            row,card=card_of(panel,item,True)
            play,down=inspect_poster(row,card,item)
            assert play_close(page,row,card,item,play,gets,codec_supported)
            if item is thread[-1]:
                download_exact(page,down,item,gets)
        panel.get_by_role("button",name="Закрыть треды").click()

        # Exact mention contrast/band and receipt nearby under the real
        # theme/accent controls. No extra original fetch on theme changes.
        before=len(gets)
        settings=open_settings(page,peer)
        for mode,theme in (("dark","Тёмная"),("light","Светлая")):
            settings.get_by_role("button",name=theme,exact=True).click()
            group=settings.get_by_role("group",name="Цветовой акцент",exact=True)
            for key,accent in (ACCENTS if all_accents else (ACCENTS[0],ACCENTS[-1])):
                group.get_by_role("button",name=accent,exact=True).click()
                expect(page.locator("html")).to_have_attribute("data-accent",key)
                assert verify_colors(page)
                page.locator('[data-profile-menu]').click()
                open_chat(page,peer)
                target=reveal_main(chat,mention_id,True)
                expect(target).to_have_attribute("data-mentioned","true")
                expect(target.locator(f'[data-mention="{user}"]')).to_be_visible()
                mention_contrast(target)
                target.focus()
                mention_contrast(target)
                audit(page,target)
                cont=reveal_main(chat,continuation,True)
                expect(cont).to_have_attribute("data-sender-group-start","false")
                time=cont.locator("time")
                if params.get("has_touch"):
                    # Tap toggles only this continuation's timestamp.
                    if cont.get_attribute("data-time-visible")=="true":
                        cont.get_by_text("Peer continuation",exact=True).tap()
                        expect(cont).to_have_attribute("data-time-visible","false")
                    cont.get_by_text("Peer continuation",exact=True).tap()
                    expect(cont).to_have_attribute("data-time-visible","true")
                else:
                    page.keyboard.press("Tab")
                    cont.focus()
                    expect(cont).to_be_focused()
                assert time.evaluate("el=>getComputedStyle(el).opacity")=="1"
                receipt=reveal_main(chat,short_id,True)
                receipt_geometry(receipt,short)
                audit(page,receipt)
                if key==ACCENTS[0][0]:
                    shot(page,label,"ru-"+mode+"-mention-receipt")
                settings=open_settings(page,peer)
        assert len(gets)==before
        settings.get_by_label("Язык",exact=True).select_option("en")
        page.locator('[data-profile-menu]').click()
        open_chat(page,peer,"en")
        row,card=card_of(chat,main[0])
        inspect_poster(row,card,main[0],"en")
        audit(page,card)
        shot(page,label,"en-poster")
        assert not deletions and not errors,(deletions,errors)
        print(f"PASS {label}: poster ratios, names, ACL/no prefetch, actual playback for all 3 shapes main/thread, legacy={'played' if legacy_played else 'native error with original download fallback'}, receipts/mentions/axe, rich={rich}",flush=True)
        return codec_supported
    except Exception:
        shot(page,label,"failure")
        raise
    finally:
        page.close()


def main():
    require_local_qa(os.environ)
    admin=call("/auth/login",json={"username":"admin","password":os.environ["ADMIN_PASSWORD"]})["access_token"]
    rich=call("/capabilities",admin,"GET")["rich_v1_write_enabled"]
    _,outsider,_=account(admin)
    supported=[]
    try:
        with sync_playwright() as pw:
            profiles=[("chromium",1366,768,None)]
            if os.getenv("QA_VIDEO_MATRIX")=="1":
                profiles.extend([("chromium",360,780,"Pixel 7"),("chromium",320,640,"Pixel 7"),
                  ("firefox",1366,768,None),("webkit",1366,768,None),("webkit",390,844,"iPhone 13")])
            for engine,width,height,device in profiles:
                user,a,_=account(admin)
                peer,b,bid=account(admin)
                browser=getattr(pw,engine).launch(**({"executable_path":os.environ["CHROMIUM_PATH"]} if engine=="chromium" and os.getenv("CHROMIUM_PATH") else {}))
                label=f"{engine}-{width}-{'rich' if rich else 'markdown'}"
                try:
                    supported.append(profile(browser,user,a,peer,b,bid,outsider,rich,label,
                        {**(pw.devices[device] if device else {}),"viewport":{"width":width,"height":height},"locale":"ru-RU"},width==320))
                finally:
                    browser.close()
        assert any(supported),"At least one actual engine must decode the synthetic video"
        print(f"Actual playback supported on {sum(supported)}/{len(supported)} profiles",flush=True)
    finally:
        cleanup_users()


if __name__=="__main__":
    main()
