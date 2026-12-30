import { useState } from 'react';
import { tr } from '../i18n';
import styles from './DecodedMessagePhoto.module.css';

// A Blob URL means the authorized bytes arrived, not that the image has
// intrinsic dimensions yet. Keep the existing placeholder in flow until
// the same image reports a successful native load. Never download twice.
export default function DecodedMessagePhoto({src,alt,className,placeholderClassName,imageClassName,
  blurClassName,onOpen,lazy=false}) {
  const [result,setResult]=useState(null);
  const [attempt,setAttempt]=useState(0);
  const state=result&&result.src===src&&result.attempt===attempt?result.status:null;
  const ready=Boolean(src&&state==='ready');
  const failed=Boolean(src&&state==='failed');
  return <div className={[styles.frame,className].filter(Boolean).join(' ')} data-photo-state={ready?'ready':failed?'failed':'pending'}>
    {!ready&&<div className={placeholderClassName} role={failed?undefined:'img'} aria-label={failed?undefined:tr('Фото')}>
      {failed?<div className={styles.error}>
        <span role="status">{tr('Не удалось прочитать изображение')}</span>
        <button type="button" onClick={()=>setAttempt(value=>value+1)}>{tr('Повторить')}</button>
      </div>:'📷'}
    </div>}
    {ready&&blurClassName&&<div className={blurClassName} style={{backgroundImage:'url('+src+')'}}/>}
    {src&&<img key={src+':'+attempt} src={src} alt={ready?alt:''} aria-hidden={!ready||undefined}
      className={[imageClassName,!ready&&styles.pending].filter(Boolean).join(' ')}
      loading={lazy?'lazy':undefined} tabIndex={ready&&onOpen?0:undefined}
      onClick={ready&&onOpen?event=>{event.stopPropagation();event.currentTarget.focus();onOpen(src);}:undefined}
      onKeyDown={ready&&onOpen?event=>{
        if(event.key==='Enter'||event.key===' '){event.preventDefault();event.stopPropagation();onOpen(src);}
      }:undefined}
      onLoad={event=>setResult({src,attempt,status:event.currentTarget.naturalWidth>0&&event.currentTarget.naturalHeight>0?'ready':'failed'})}
      onError={()=>setResult({src,attempt,status:'failed'})}/>}
  </div>;
}
