import { useState } from 'react';
import { tr,useLanguage } from '../../i18n';
import { api } from '../../services/api';
import { usePagedApiList } from '../../hooks/usePagedApiList';
import { fmtDateTime } from '../../utils/format';
import toast from 'react-hot-toast';
import styles from './AdminInvitesPanel.module.css';

function SessionCard({session,current,busy,onRevoke}) {
  const device=[session.browser,session.platform].filter(Boolean).join(' · ') || tr('Неизвестное устройство');
  return <article className={styles.card} data-session-id={session.id}>
    <div className={styles.row}><strong>{device}</strong>{current && <span className={styles.status} data-status="active">{tr('Это устройство')}</span>}</div>
    <small>{session.created_at ? tr('Вход: {}',fmtDateTime(session.created_at)) : tr('Дата входа неизвестна')}</small>
    {session.last_used_at && <small>{tr('Последнее обновление: {}',fmtDateTime(session.last_used_at))}</small>}
    <small>{tr('Действует до: {}',fmtDateTime(session.expires_at))}</small>
    {!current && <button type="button" className={styles.danger} disabled={busy} onClick={()=>onRevoke(session)}>{tr('Завершить сеанс')}</button>}
  </article>;
}

export default function SessionsPanel() {
  useLanguage();
  const [busy,setBusy] = useState(false);
  const {page,error,more,reload,loadMore} = usePagedApiList('/auth/sessions?limit=30','sessions','offset','next_offset');
  async function revoke(session) {
    if (busy || !window.confirm(tr('Завершить этот сеанс? На другом устройстве потребуется снова войти.'))) return;
    setBusy(true);
    try { await api(`/auth/sessions/${session.id}`,'DELETE'); reload(); toast.success(tr('Сеанс завершён')); }
    catch (e) { toast.error(e.message); }
    finally { setBusy(false); }
  }
  async function revokeOthers() {
    if (busy || !window.confirm(tr('Завершить все остальные сеансы? Это устройство останется в аккаунте.'))) return;
    setBusy(true);
    try { await api('/auth/sessions/revoke-others','POST'); reload(); toast.success(tr('Другие сеансы завершены')); }
    catch (e) { toast.error(e.message); }
    finally { setBusy(false); }
  }
  return <section className={styles.panel} aria-label={tr('Активные сеансы')}>
    <p className={styles.hint}>{tr('Проверьте, где выполнен вход. Название устройства приблизительное; завершение сеанса отзывает его доступ.')}</p>
    {error ? <div role="alert" className={styles.empty}>{error}<button onClick={reload}>{tr('Повторить')}</button></div>
      : !page ? <div role="status" className={styles.empty}>{tr('Загрузка...')}</div> : <>
        <section className={styles.list} aria-label={tr('Текущий сеанс')}>
          <h3>{tr('Текущий сеанс')}</h3>
          <SessionCard session={page.current_session} current />
        </section>
        <div className={styles.toolbar}><h3 style={{flex:1}}>{tr('Другие сеансы')}</h3><button type="button" onClick={reload}>{tr('Обновить список')}</button></div>
        {page.legacy_scan_pending && <p className={styles.hint}>{tr('Проверяются старые сеансы. Обновите список для продолжения.')}</p>}
        <button type="button" className={styles.danger} disabled={busy || (!page.sessions.length && !page.legacy_scan_pending && page.next_offset == null)} onClick={revokeOthers}>{tr('Завершить все остальные сеансы')}</button>
        <section className={styles.list} aria-label={tr('Другие сеансы')}>
          {!page.sessions.length && <div className={styles.empty}>{tr('Других сеансов нет')}</div>}
          {page.sessions.map(session=><SessionCard key={session.id} session={session} busy={busy} onRevoke={revoke} />)}
          {page.next_offset != null && <button disabled={more} onClick={loadMore}>{tr(more ? 'Загрузка...' : 'Показать ещё')}</button>}
        </section>
      </>}
  </section>;
}
