import { useCallback, useEffect, useRef, useState } from 'react';
import { tr } from '../i18n';
import { api } from '../services/api';
import useAppStore from '../store/useAppStore';
import { videoBlob } from '../utils/inlineVideo';
import { captureLocalVideo, posterPath } from '../utils/videoPoster';
import { useVideoPoster } from '../hooks/useVideoPoster';
import styles from './FileAttachment.module.css';

// One explicitly opened preview in the workspace; no offscreen video cache.
let activePreview = null;

export default function InlineVideo({ attachment, posterOwner = false }) {
  const posterRef=useRef(null);
  const {status:posterStatus,url:posterUrl,reload:reloadPoster}=useVideoPoster(attachment,posterRef);
  const attemptedPoster=useRef(false);
  const sessionVersion = useAppStore(state=>state.sessionVersion);
  const scope = `${sessionVersion}:${attachment.url}:${attachment.name}:${attachment.size}`;
  const lease = useRef(null);
  const [result,setResult] = useState(null);
  const current = result?.scope===scope ? result : null;

  const release = useCallback(() => {
    const operation = lease.current;
    lease.current = null;
    if (!operation) return;
    if (activePreview===operation) activePreview=null;
    operation.controller.abort();
    if (operation.url) URL.revokeObjectURL(operation.url);
  }, []);
  const close = useCallback(() => { release(); setResult(null); }, [release]);

  useEffect(() => {
    // Cleanup on unmount, a recycled message row or a replaced login session.
    return release;
  }, [scope,release]);

  async function open() {
    if (current?.status==='loading' || current?.status==='ready') return;
    activePreview?.close();
    release();
    attemptedPoster.current=false;
    const operation = {controller:new AbortController(),url:null,close};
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
    release();
    setResult({scope,status:'error',message:tr('Видео не поддерживается браузером. Скачайте файл.')});
  }

  return <div className={styles.videoPreview} ref={posterRef}>
    {current?.status==='ready' ? <>
      <video src={current.url} className={styles.player} controls playsInline autoPlay
        preload="metadata" aria-label={tr('Видео {}',attachment.name)} onError={playbackError} />
      <button type="button" className={styles.videoClose} onClick={close}>{tr('Закрыть видео')}</button>
    </> : current?.status==='loading' ? <div className={styles.videoLoading} role="status">
      <span>{tr('Загрузка видео…')}</span><button type="button" className={styles.videoClose} onClick={close}>{tr('Отмена')}</button>
    </div> : <>
      {current?.status==='error' && <div className={styles.videoError} role="alert">{current.message}</div>}
      <button type="button" className={styles.videoOpen} data-has-poster={String(Boolean(posterUrl))} aria-label={tr('Воспроизвести видео {}',attachment.name)} onClick={open}>
        {posterUrl && <img className={styles.poster} src={posterUrl} alt="" />}
        <span className={styles.playOverlay}><span aria-hidden="true">▶</span>{tr('Воспроизвести видео')}</span>
      </button>
    </>}
  </div>;
}
