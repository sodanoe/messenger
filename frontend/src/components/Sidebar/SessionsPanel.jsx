import { useLayoutEffect,useRef,useState,useSyncExternalStore } from 'react';
import { tr,useLanguage } from '../../i18n';
import { api } from '../../services/api';
import useAppStore from '../../store/useAppStore';
import { usePagedApiList } from '../../hooks/usePagedApiList';
import { fmtDateTime } from '../../utils/format';
import { createProfileMutationGate } from '../../utils/profileEditing';
import toast from 'react-hot-toast';
import styles from './SessionsPanel.module.css';

const sessionMutation=createProfileMutationGate(()=>{
  useAppStore.getState().syncSession();
  const state=useAppStore.getState();
  return {session:state.sessionVersion,userId:state.me?.id};
});
const notice={id:'session-action-result',style:{pointerEvents:'none'}};

function RefreshIcon(){
  return <svg width="20" height="20" viewBox="0 0 24 24" fill="none" stroke="currentColor" strokeWidth="1.8"
    strokeLinecap="round" strokeLinejoin="round" aria-hidden="true">
    <path d="M20 11a8 8 0 1 0-2.4 5.7M20 4v7h-7"/>
  </svg>;
}

function SessionCard({session,current,busy,onRevoke}) {
  const device=[session.browser,session.platform].filter(Boolean).join(' · ') || tr('Неизвестное устройство');
  return <article className={styles.card} data-session-id={session.id}>
    <div className={styles.row}><strong>{device}</strong>{current&&<span className={styles.current}>{tr('Это устройство')}</span>}</div>
    <small>{session.created_at?tr('Вход: {}',fmtDateTime(session.created_at)):tr('Дата входа неизвестна')}</small>
    <small>{session.last_used_at?tr('Активность: {}',fmtDateTime(session.last_used_at)):tr('Активность неизвестна')}</small>
    <details className={styles.details}>
      <summary aria-label={`${tr('Подробности сеанса')} — ${device}`}>{tr('Подробности сеанса')}</summary>
      <small>{tr('Действует до: {}',fmtDateTime(session.expires_at))}</small>
    </details>
    {!current&&<button type="button" className={styles.danger} disabled={busy} onClick={()=>onRevoke(session)}>{tr('Завершить сеанс')}</button>}
  </article>;
}

export default function SessionsPanel() {
  useLanguage();
  const identity={session:useAppStore(s=>s.sessionVersion),userId:useAppStore(s=>s.me?.id)};
  const busy=Boolean(useSyncExternalStore(sessionMutation.subscribe,()=>sessionMutation.busy(identity)));
  const mounted=useRef(false);
  useLayoutEffect(()=>{mounted.current=true;return()=>{mounted.current=false;};},[]);
  const [actionError,setActionError]=useState('');
  const {page,error,more,reload,loadMore}=usePagedApiList('/auth/sessions?limit=30','sessions','offset','next_offset');
  // The current SID must never appear as an individual revoke action here.
  // The API also supports intentional logout via its independent route.
  const others=page?.sessions.filter(session=>session.id!==page.current_session.id)??[];
  async function revoke(session) {
    if(busy||!page||session?.id===page.current_session.id)return;
    const all=!session;
    if(all&&!others.length&&!page.legacy_scan_pending&&page.next_offset==null)return;
    if(!window.confirm(tr(all?'Завершить все остальные сеансы? Это устройство останется в аккаунте.':
      'Завершить этот сеанс? На другом устройстве потребуется снова войти.')))return;
    const task=sessionMutation.begin('revoke',identity);
    if(!task)return;
    setActionError('');
    try{
      await api(all?'/auth/sessions/revoke-others':`/auth/sessions/${session.id}`,all?'POST':'DELETE');
      if(!task.isCurrent())return;
      if(mounted.current)reload();
      toast.success(tr(all?'Другие сеансы завершены':'Сеанс завершён'),notice);
    }catch{
      if(!task.isCurrent())return;
      const message=tr('Не удалось подтвердить завершение сеанса. Обновите список и проверьте состояние.');
      if(mounted.current)setActionError(message);
      else toast.error(message,notice);
    }finally{task.finish();}
  }
  const loading=!page&&!error;
  function refresh(){
    if(loading||busy)return;
    setActionError('');reload();
  }
  const refreshLabel=tr('Обновить список сеансов');
  return <section className={styles.panel} aria-label={tr('Активные сеансы')} aria-busy={loading||busy}>
    <div className={styles.toolbar}>
      <p className={styles.hint}>{tr('Название устройства приблизительное. Активность — время последнего обновления сеанса.')}</p>
      <button type="button" className={styles.refresh} aria-label={refreshLabel} title={refreshLabel} aria-disabled={loading||busy} onClick={refresh}>
        <RefreshIcon/>
      </button>
    </div>
    {actionError&&<p role="alert" className={styles.error}>{actionError}</p>}
    {error?<div role="alert" className={styles.error}>{tr('Не удалось загрузить список сеансов.')}
      <button type="button" onClick={refresh}>{tr('Повторить')}</button></div>
      :loading?<div role="status" className={styles.hint}>{tr('Загрузка...')}</div>:<>
        <section className={styles.list} aria-label={tr('Текущий сеанс')}>
          <h3>{tr('Текущий сеанс')}</h3>
          <SessionCard session={page.current_session} current/>
        </section>
        <section className={styles.list} aria-label={tr('Другие сеансы')}>
          <h3>{tr('Другие сеансы')}</h3>
          {page.legacy_scan_pending&&<p className={styles.hint}>{tr('Проверяются старые сеансы. Обновите список для продолжения.')}</p>}
          <button type="button" className={styles.danger} disabled={busy||(!others.length&&!page.legacy_scan_pending&&page.next_offset==null)}
            onClick={()=>revoke(null)}>{tr('Завершить все остальные сеансы')}</button>
          {!others.length&&<p className={styles.hint}>{tr('Других сеансов нет')}</p>}
          {others.map(session=><SessionCard key={session.id} session={session} busy={busy} onRevoke={revoke}/>)}
          {page.next_offset!=null&&<button type="button" disabled={more||busy} onClick={loadMore}>{tr(more?'Загрузка...':'Показать ещё')}</button>}
        </section>
      </>}
  </section>;
}
