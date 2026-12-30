import { useEffect, useRef, useState } from 'react';
import { tr, useLanguage } from '../../i18n';
import { api } from '../../services/api';
import useAppStore from '../../store/useAppStore';
import { createGiphySearch, GIPHY_POLICY } from '../../utils/giphySearch';
import { parseGiphyPermalink } from '../../utils/giphyPermalink';
import attribution from '../../assets/giphy-powered-by.png';
import styles from './GiphySearchPanel.module.css';

export default function GiphySearchPanel({onClose,onInsert}) {
  useLanguage();
  const account=useAppStore(s=>s.me?.id);
  const session=useAppStore(s=>s.sessionVersion);
  return account?<AccountGiphySearch key={session+':'+account} {...{account,session,onClose,onInsert}}/>:null;
}
function AccountGiphySearch({session,account,onClose,onInsert}) {
  const [available,setAvailable]=useState(null);
  const [error,setError]=useState(false);
  const [checking,setChecking]=useState(false);
  const [query,setQuery]=useState('');
  const [copyStatus,setCopyStatus]=useState('');
  const [state,setState]=useState(null);
  const currentSearch=useRef(null);
  const lifetime=useRef(null);
  const pending=useRef(false);
  const current=()=>{
    const live=useAppStore.getState();
    return Boolean(lifetime.current&&!lifetime.current.signal.aborted&&live.sessionVersion===session&&live.me?.id===account);
  };
  useEffect(()=>{
    const controller=new AbortController();
    lifetime.current=controller;
    api('/users/me/giphy','GET',null,true,controller.signal).then(result=>{
      if(!controller.signal.aborted)setAvailable(result.online_available===true);
    }).catch(()=>{if(!controller.signal.aborted){setAvailable(false);setError(true);}});
    return ()=>{
      controller.abort();
      currentSearch.current?.close();
      currentSearch.current=null;
      pending.current=false;
    };
  },[session,account]);

  async function consent() {
    if(!current()||pending.current)return;
    pending.current=true;
    setChecking(true);
    setError(false);
    try {
      // Only a deliberate user action may obtain the browser-public key.
      const result=await api('/users/me/giphy/consent','POST',{accepted:true},true,lifetime.current.signal);
      if(!current())return;
      const search=createGiphySearch({
        apiKey:result.api_key,
        fetchImpl:window.fetch.bind(window),
        onChange:next=>{if(current())setState(next);},
      });
      currentSearch.current=search;
      search.acceptDisclosure(); // does not issue any GIPHY request itself
    } catch { if(current())setError(true); }
    finally { pending.current=false;if(current())setChecking(false); }
  }
  function revoke() {
    const search=currentSearch.current;
    currentSearch.current=null;
    search?.close();
    setState(null);setQuery('');setError(false);setCopyStatus('');
  }
  async function search(action) {
    if(!current()||pending.current||!currentSearch.current)return;
    const search=currentSearch.current;
    pending.current=true;
    setChecking(true);setError(false);setCopyStatus('');
    try {
      // Re-read the same-origin flag before each explicitly requested page,
      // never send the query to Messenger. No automatic provider requests.
      const result=await api('/users/me/giphy','GET',null,true,lifetime.current.signal);
      if(!current()||currentSearch.current!==search)return;
      if(!result.online_available){revoke();setAvailable(false);return;}
      if(action==='more')await search.more();else await search.submit(query);
    } catch { if(current()&&currentSearch.current===search){revoke();setError(true);} }
    finally { pending.current=false;if(current())setChecking(false); }
  }
  async function copyLink(link) {
    try {
      await navigator.clipboard.writeText(link);
      if(current())setCopyStatus(tr('Ссылка GIPHY скопирована'));
    } catch { if(current())setCopyStatus(tr('Не удалось скопировать ссылку')); }
  }
  const busy=checking||state?.status==='searching';
  return <section className={styles.picker} aria-label={tr('Поиск GIPHY')}>
    <header className={styles.header}>
      <strong>{tr('Поиск GIPHY')}</strong>
      <button type="button" onClick={onClose} aria-label={tr('Закрыть')}>✕</button>
    </header>
    {available===null ? <p role="status">{tr('Загрузка…')}</p> : !available ?
      <p>{tr('Онлайн-поиск GIPHY выключен администратором.')}</p> : !state ?
      <>
        <p>{tr('GIPHY получает поисковые запросы, IP-адрес и данные браузера. Поиск и предпросмотр работают напрямую через GIPHY, не через Messenger.')}</p>
        <a href="https://support.giphy.com/hc/en-us/articles/360032872931-GIPHY-Privacy-Policy" rel="noopener noreferrer" target="_blank">{tr('Политика приватности GIPHY')}</a>
        <button type="button" disabled={checking} onClick={consent}>{tr('Разрешить поиск GIPHY')}</button>
      </> : <>
        <form className={styles.search} onSubmit={event=>{event.preventDefault();search('submit');}}>
          <input type="search" value={query} onChange={event=>setQuery(event.target.value)} maxLength={GIPHY_POLICY.queryLimit}
            placeholder={tr('Поиск GIPHY')} aria-label={tr('Поиск GIPHY')} autoComplete="off" disabled={busy}/>
          <button type="submit" disabled={busy||!query.trim()}>{tr('Найти')}</button>
        </form>
        {state.status==='searching'||checking?<p role="status">{tr('Загрузка…')}</p>:state.status==='empty'?<p>{tr('Нет GIF')}</p>:null}
        <p className={styles.hint}>{tr('Можно вставить ссылку на GIF. Она не отправляется автоматически.')}</p>
        <div className={styles.grid}>
          {state.items.map((item,index)=><div key={item.id+':'+index} className={styles.tile}>
            <a href={item.sourceUrl} target="_blank" rel="noopener noreferrer">
              <img src={item.previewUrl} alt={item.title} loading="lazy" referrerPolicy="no-referrer"/>
              <span>{item.title}</span>
              {item.credit&&<small>{item.credit}</small>}
            </a>
            <button type="button" onClick={()=>copyLink(item.sourceUrl)}>{tr('Копировать ссылку')}</button>
            {onInsert&&parseGiphyPermalink(item.sourceUrl)&&<button type="button" onClick={()=>onInsert(item.sourceUrl)}>{tr('Вставить ссылку')}</button>}
          </div>)}
        </div>
        {copyStatus&&<p role="status">{copyStatus}</p>}
        {state.hasMore&&<button type="button" disabled={busy} onClick={()=>search('more')}>{tr('Показать ещё')}</button>}
        <button type="button" onClick={revoke}>{tr('Отключить поиск GIPHY')}</button>
      </>}
    {error||state?.status==='error'?<p role="alert">{tr('GIPHY недоступен. Попробуйте позже.')}</p>:null}
    <footer><img className={styles.attribution} src={attribution} width="200" height="26" alt="Powered By GIPHY"/></footer>
  </section>;
}
