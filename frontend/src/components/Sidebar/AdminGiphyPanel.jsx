import { useEffect, useRef, useState } from 'react';
import { tr, useLanguage } from '../../i18n';
import { api } from '../../services/api';
import useAppStore from '../../store/useAppStore';
import styles from './AdminInvitesPanel.module.css';

export default function AdminGiphyPanel() {
  useLanguage();
  const session=useAppStore(s=>s.sessionVersion);
  const owner=useAppStore(s=>Boolean(s.me?.can_manage_roles));
  return owner ? <OwnerGiphyPanel key={session} session={session}/> : null;
}

function OwnerGiphyPanel({session}) {
  const [status,setStatus]=useState(null);
  const [apiKey,setApiKey]=useState('');
  const [busy,setBusy]=useState(false);
  const [error,setError]=useState(false);
  const [reload,setReload]=useState(0);
  const active=useRef(false);
  function current() {
    const live=useAppStore.getState();
    return active.current&&live.sessionVersion===session&&Boolean(live.me?.can_manage_roles);
  }
  useEffect(()=>{
    active.current=true;
    const controller=new AbortController();
    api('/admin/giphy','GET',null,true,controller.signal).then(result=>{
      if(!controller.signal.aborted&&useAppStore.getState().sessionVersion===session){setStatus(result);setError(false);}
    }).catch(()=>{if(!controller.signal.aborted)setError(true);});
    return ()=>{active.current=false;controller.abort();};
  },[session,reload]);

  async function save(action,value=null) {
    if(busy||!current()||(action==='save'&&!/^[A-Za-z0-9_-]{16,128}$/.test(value)))return;
    setBusy(true);
    setError(false);
    // Do not retain, echo, or place the key in local storage, URL or toast.
    setApiKey('');
    try {
      const result=await api('/admin/giphy','PATCH',{action,...(action==='save'?{api_key:value}:{})});
      if(current())setStatus(result);
    } catch { if(current())setError(true); }
    finally { if(current())setBusy(false); }
  }
  return <section className={styles.panel} aria-label="GIPHY">
    <div className={styles.row}><h3>GIPHY</h3>
      <button type="button" disabled={busy} onClick={()=>setReload(n=>n+1)}>{tr('Обновить')}</button>
    </div>
    <p className={styles.hint}>{tr('Онлайн-поиск GIF готовится отдельно. Сохранение ключа не включает поиск.')}</p>
    <article className={styles.card}>
      <strong>{status?.configured ? tr('Ключ сохранён') : status ? tr('Ожидает API-ключ') : tr('Загрузка…')}</strong>
      <span>{status?.online_available ? tr('Готов к подтверждению пользователем') : tr('Онлайн-поиск выключен')}</span>
      {status?.configured&&!status?.deployment_ready&&<small>{tr('Подключение ждёт проверки брендинга и клиента. Ключ пока не выдаётся пользователям.')}</small>}
      <small>{tr('Ключ Web API будет виден пользователям в браузере после подключения GIPHY. Это не пароль и не приватный серверный ключ.')}</small>
      <small>{tr('GIPHY получает поисковые запросы и сетевые данные только после согласия пользователя. Медиа GIPHY не сохраняются в локальной библиотеке.')}</small>
      <a href="https://developers.giphy.com/" target="_blank" rel="noopener noreferrer">{tr('Получить ключ на GIPHY Developers')}</a>
    </article>
    {error&&<p role="alert">{tr('Не удалось прочитать или сохранить настройки GIPHY.')}</p>}
    <form className={styles.botForm} onSubmit={event=>{event.preventDefault();save('save',apiKey);}}>
      <label>{tr('GIPHY Web API-ключ')}
        <input type="password" className={styles.search} value={apiKey} onChange={event=>setApiKey(event.target.value)}
          autoComplete="off" spellCheck={false} minLength={16} maxLength={128}
          required disabled={busy||!status}/>
      </label>
      <div className={styles.actions}>
        <button type="submit" disabled={busy||!status||!(/^[A-Za-z0-9_-]{16,128}$/).test(apiKey)}>{tr('Сохранить')}</button>
        {status?.configured&&status.deployment_ready&&!status.enabled&&<button type="button" disabled={busy}
          onClick={()=>{if(confirm(tr('Разрешить пользователям подключать GIPHY после согласия?')))save('enable');}}>{tr('Разрешить GIPHY')}</button>}
        {status?.enabled&&<button type="button" disabled={busy} onClick={()=>save('disable')}>{tr('Выключить GIPHY')}</button>}
        {status?.configured&&<button type="button" className={styles.danger} disabled={busy}
          onClick={()=>{if(confirm(tr('Удалить сохранённый ключ GIPHY?')))save('clear');}}>{tr('Удалить ключ')}</button>}
      </div>
      <small>{tr('Создайте отдельное приложение Web/API в панели разработчика GIPHY. Не используйте ключи для других приложений.')}</small>
    </form>
  </section>;
}
