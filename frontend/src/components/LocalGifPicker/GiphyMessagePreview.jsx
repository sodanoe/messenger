import { useEffect, useRef, useState } from 'react';
import { tr,useLanguage } from '../../i18n';
import { api } from '../../services/api';
import useAppStore from '../../store/useAppStore';
import { messageGiphyLinks,parseGiphyPermalink } from '../../utils/giphyPermalink';
import { fetchGiphyPreview } from '../../utils/giphySearch';
import attribution from '../../assets/giphy-powered-by.png';
import styles from './GiphyMessagePreview.module.css';

// The component is inert on message render, including search/history/threads.
export default function MessageGiphyPreviews({message}) {
  const account=useAppStore(s=>s.me?.id);
  const session=useAppStore(s=>s.sessionVersion);
  const links=messageGiphyLinks(message);
  if(!account||!links.length)return null;
  return <div className={styles.group}>{links.map(link=><GiphyMessagePreview
    key={session+':'+account+':'+message.id+':'+link.url} {...{account,session}} permalink={link.url}/>)}</div>;
}

function GiphyMessagePreview({permalink,session,account}) {
  useLanguage();
  const [phase,setPhase]=useState('idle');
  const [preview,setPreview]=useState(null);
  const operation=useRef(null);
  const current=controller=>{
    const live=useAppStore.getState();
    return operation.current===controller&&!controller.signal.aborted&&live.sessionVersion===session&&live.me?.id===account;
  };
  function hide() {
    operation.current?.abort();
    operation.current=null;
    setPreview(null);setPhase('idle');
  }
  useEffect(()=>()=>{operation.current?.abort();operation.current=null;},[]);
  async function show() {
    if(operation.current||!parseGiphyPermalink(permalink))return;
    const controller=new AbortController();
    operation.current=controller;setPhase('checking');
    try {
      const result=await api('/users/me/giphy','GET',null,true,controller.signal);
      if(current(controller))setPhase(result.online_available===true?'consent':'unavailable');
    }catch{if(current(controller))setPhase('unavailable');}
    finally{if(operation.current===controller)operation.current=null;}
  }
  async function consent() {
    if(operation.current||phase!=='consent')return;
    const controller=new AbortController();
    operation.current=controller;setPhase('loading');
    try {
      // The server gates fresh key disclosure on current admin activation;
      // neither the link nor the GIF ID is sent with the consent request.
      const result=await api('/users/me/giphy/consent','POST',{accepted:true},true,controller.signal);
      if(!current(controller))return;
      const item=await fetchGiphyPreview({apiKey:result.api_key,permalink,fetchImpl:window.fetch.bind(window),signal:controller.signal});
      if(current(controller)){setPreview(item);setPhase('ready');}
    }catch{if(current(controller)){setPreview(null);setPhase('unavailable');}}
    finally{if(operation.current===controller)operation.current=null;}
  }
  return <section className={styles.preview} aria-label={tr('GIF GIPHY')} onClick={event=>event.stopPropagation()}>
    {phase==='idle'?<button type="button" onClick={show}>{tr('Показать GIF GIPHY')}</button>:<>
      {phase==='checking'||phase==='loading'?<span role="status">{tr('Загрузка…')}</span>:null}
      {phase==='consent'&&<>
        <p>{tr('GIPHY получит идентификатор GIF, IP-адрес и данные браузера только после вашего согласия.')}</p>
        <a href="https://support.giphy.com/hc/en-us/articles/360032872931-GIPHY-Privacy-Policy" target="_blank" rel="noopener noreferrer">{tr('Политика приватности GIPHY')}</a>
        <button type="button" onClick={consent}>{tr('Разрешить просмотр GIF GIPHY')}</button>
      </>}
      {phase==='ready'&&preview&&<>
        <img className={styles.gif} src={preview.previewUrl} alt={preview.title} referrerPolicy="no-referrer"
          onError={()=>{setPreview(null);setPhase('unavailable');}}/>
        {preview.credit&&<small>{preview.credit}</small>}
      </>}
      {phase==='unavailable'&&<p role="status">{tr('GIF GIPHY недоступен. Используйте обычную ссылку в сообщении.')}</p>}
      <button type="button" onClick={hide}>{tr('Скрыть GIF GIPHY')}</button>
      <img className={styles.attribution} src={attribution} width="200" height="26" alt="Powered By GIPHY"/>
    </>}
  </section>;
}
