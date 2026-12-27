import { useCallback, useEffect, useLayoutEffect, useRef, useState } from 'react';
import { tr } from '../i18n';
import { api } from '../services/api';
import useAppStore from '../store/useAppStore';
import { isTechnicalVideoName, observeVideoFrame, videoBlob, videoDimensions, videoNameParts } from '../utils/inlineVideo';
import { captureLocalVideo, posterPath } from '../utils/videoPoster';
import { useVideoPoster } from '../hooks/useVideoPoster';
import styles from './FileAttachment.module.css';

// One explicitly opened preview in the workspace; no offscreen video cache.
let activePreview = null;

export default function InlineVideo({ attachment, posterOwner = false, download, busy, sizeLabel }) {
  const posterRef=useRef(null);
  const {status:posterStatus,url:posterUrl,reload:reloadPoster}=useVideoPoster(attachment,posterRef);
  const attemptedPoster=useRef(false);
  const openButton=useRef(null),closeButton=useRef(null),focusIntent=useRef(null);
  const [posterInfo,setPosterInfo]=useState(null);
  const sessionVersion = useAppStore(state=>state.sessionVersion);
  const scope = `${sessionVersion}:${attachment.url}:${attachment.name}:${attachment.size}`;
  const lease = useRef(null);
  const [result,setResult] = useState(null);
  const current = result?.scope===scope ? result : null;
  const poster=posterInfo?.scope===scope&&posterInfo?.url===posterUrl?posterInfo:null;
  const posterDimensions=poster?.dimensions??null;

  const release = useCallback(() => {
    const operation = lease.current;
    lease.current = null;
    if (!operation) return;
    if (activePreview===operation) activePreview=null;
    operation.controller.abort();
    operation.stopFrame?.();
    // Some native decoders keep resources until explicitly reset, even after
    // React removes the element. Dispose only this operation's exact source
    // before revoking its Blob; never touch a recycled/newer player.
    const player=operation.player;
    if(player&&operation.url&&player.getAttribute('src')===operation.url){
      try {
        player.pause();
        player.removeAttribute('src');
        player.load();
      } catch { /* Still revoke this private Blob if native teardown fails. */ }
    }
    operation.player=null;
    if (operation.url) URL.revokeObjectURL(operation.url);
  }, []);
  const attachPlayer=useCallback(node=>{
    const operation=lease.current;
    if(!node||operation?.url!==node.getAttribute('src')||operation.player===node)return;
    operation.stopFrame?.();
    operation.player=node;
    operation.stopFrame=observeVideoFrame(node,()=>{
      if(lease.current!==operation||operation.controller.signal.aborted||
         operation.player!==node||node.getAttribute('src')!==operation.url)return;
      setResult(previous=>previous?.scope===operation.scope&&previous.url===operation.url?
        {...previous,frameReady:true}:previous);
    });
  },[]);
  const close = useCallback(() => { release(); setResult(null); }, [release]);
  function closeFromControl(){
    focusIntent.current='open';
    close();
  }
  useLayoutEffect(()=>{
    const target=focusIntent.current==='open'&&(!current||current.status==='error')?openButton.current:
      focusIntent.current==='close'&&['loading','ready'].includes(current?.status)?closeButton.current:null;
    if(target){focusIntent.current=null;target.focus({preventScroll:true});}
  },[current,scope]);

  useEffect(() => {
    // Cleanup on unmount, a recycled message row or a replaced login session.
    return release;
  }, [scope,release]);

  async function open(event) {
    if (current?.status==='loading' || current?.status==='ready') return;
    focusIntent.current=event.detail===0?'close':null;
    activePreview?.close();
    release();
    attemptedPoster.current=false;
    const operation = {controller:new AbortController(),url:null,scope,close};
    lease.current = operation;
    activePreview = operation;
    setResult({scope,status:'loading'});
    const valid = () => lease.current===operation && activePreview===operation &&
      !operation.controller.signal.aborted && useAppStore.getState().sessionVersion===sessionVersion;
    try {
      const blob = await api(attachment.url,'GET',null,true,operation.controller.signal);
      if (!valid()) return;
      const verified = await videoBlob(attachment,blob);
      if (!valid()) return;
      operation.blob=verified;
      operation.url = URL.createObjectURL(verified);
      setResult({scope,status:'ready',url:operation.url});
    } catch (error) {
      if (!valid()) return;
      if(document.activeElement===closeButton.current)focusIntent.current='open';
      release();
      setResult({scope,status:'error',message:error?.status ? error.message : tr('Не удалось открыть видео. Скачайте файл.')});
    }
  }

  // Legacy owner playback already downloaded the authorized bytes. Decode a
  // separate local first frame; never seek or interrupt the playing element.
  useEffect(()=>{
    if(!posterOwner || posterStatus!=='missing' || current?.status!=='ready' || attemptedPoster.current)return;
    const operation=lease.current;
    if(!operation?.blob || operation.controller.signal.aborted)return;
    attemptedPoster.current=true;
    async function createMissingPoster(){
      try {
        const file=new File([operation.blob],attachment.name,{type:operation.blob.type});
        const image=await captureLocalVideo(file,operation.controller.signal);
        if(!image || lease.current!==operation || useAppStore.getState().sessionVersion!==sessionVersion)return;
        const body=new FormData();
        body.append('file',image,'poster.jpg');
        await api(posterPath(attachment),'POST',body,true,AbortSignal.timeout(6000));
        if(useAppStore.getState().sessionVersion===sessionVersion)reloadPoster();
      } catch { /* Optional, playback and original downloads stay available. */ }
    }
    void createMissingPoster();
  },[posterOwner,posterStatus,current?.status,attachment,sessionVersion,reloadPoster]);

  function playbackError() {
    if (current?.status!=='ready' || lease.current?.url!==current.url) return;
    if(document.activeElement===closeButton.current)focusIntent.current='open';
    release();
    setResult({scope,status:'error',message:tr('Видео не поддерживается браузером. Скачайте файл.')});
  }

  function posterLoaded(event){
    const image=event.currentTarget;
    setPosterInfo({scope,url:posterUrl,dimensions:videoDimensions(image.naturalWidth,image.naturalHeight)});
  }
  function posterFailed(){
    setPosterInfo({scope,url:posterUrl,failed:true});
  }
  function playerLoaded(event){
    const video=event.currentTarget,dimensions=videoDimensions(video.videoWidth,video.videoHeight);
    if(!dimensions||!current?.url||lease.current?.url!==current.url)return;
    setResult(previous=>previous?.scope===scope&&previous.url===current.url?
      {...previous,dimensions}:previous);
  }

  const [nameStart,nameEnd]=videoNameParts(attachment.name);
  const technical=isTechnicalVideoName(attachment.name);
  const pending=current?.status==='loading'||current?.status==='ready'&&!current.frameReady;
  const showingPoster=Boolean(posterUrl&&posterDimensions)&&!current?.frameReady;
  const dimensions=showingPoster?posterDimensions:current?.dimensions??posterDimensions;
  // Include all visible label content as well as the original filename in
  // accessible names. This is especially important when the visual label is
  // generic, and keeps voice/screen-reader controls aligned with the footer.
  const footerLabel=technical?`${tr('Видео')} · ${sizeLabel}`:`${attachment.name} ${sizeLabel}`;
  const playLabel=technical?`${tr('Воспроизвести видео {}',attachment.name)} — ${footerLabel}`:
    `${tr('Воспроизвести видео {}',attachment.name)} ${sizeLabel}`;
  const controlLabel=action=>`${tr(action)} — ${footerLabel}${technical?` (${attachment.name})`:''}`;
  const footer = (icon) => <span className={styles.videoFooter}>
    <span className={styles.videoIcon} aria-hidden="true">{icon}</span>
    <span className={styles.videoName} title={attachment.name} data-video-name data-video-technical={String(technical)}>
      {technical?tr('Видео'):<><span className={styles.videoNameStart}>{nameStart}</span><span className={styles.videoNameEnd}>{nameEnd}</span></>}
    </span>{' '}
    <small className={styles.videoSize}>{sizeLabel}</small>
  </span>;

  return <div className={styles.videoCard} ref={posterRef} data-video-card data-poster-visible={String(showingPoster)}
    data-media-ratio={String(Boolean(dimensions))} style={dimensions?{'--video-ratio':dimensions.width/dimensions.height}:undefined}>
    {current?.status==='error' && <div className={styles.videoError} role="alert">{current.message}</div>}
    <div className={styles.videoStage}>
      {current?.status==='ready' && <video ref={attachPlayer} src={current.url} className={styles.player}
        data-covered={String(showingPoster)} controls={!showingPoster} playsInline autoPlay
        aria-hidden={showingPoster||undefined} tabIndex={showingPoster?-1:undefined}
        preload="metadata" aria-label={tr('Видео {}',attachment.name)} onLoadedMetadata={playerLoaded} onResize={playerLoaded} onError={playbackError} />}
      {posterUrl&&!poster?.failed&&<img className={styles.poster} src={posterUrl} alt="" data-ready={String(showingPoster)}
        onLoad={posterLoaded} onError={posterFailed}/> }
      {pending && <div className={styles.videoLoading} data-overlay={String(showingPoster)} role="status">{tr('Загрузка видео…')}</div>}
    </div>
    {current?.status==='ready'||current?.status==='loading' ?
      <button type="button" ref={closeButton} className={styles.videoClose}
        title={tr(pending?'Отменить загрузку видео':'Закрыть видео')}
        aria-label={controlLabel(pending?'Отменить загрузку видео':'Закрыть видео')}
        onClick={closeFromControl}>{footer('×')}</button> :
      <button type="button" ref={openButton} className={styles.videoOpen} data-has-poster={String(showingPoster)} title={attachment.name}
        aria-label={playLabel} onClick={open}>{footer('▶')}</button>}
    <button type="button" className={styles.videoDownload} disabled={busy} onClick={download}
      title={busy ? tr('Скачивание…') : tr('Скачать {}', attachment.name)}
      aria-label={tr('Скачать {}', attachment.name)} aria-busy={busy}>
      <span aria-hidden="true">{busy ? '…' : '↓'}</span>
    </button>
  </div>;
}
