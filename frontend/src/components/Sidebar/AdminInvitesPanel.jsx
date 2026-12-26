import { useState } from 'react';
import { tr,useLanguage } from '../../i18n';
import { api } from '../../services/api';
import useAppStore from '../../store/useAppStore';
import { usePagedApiList } from '../../hooks/usePagedApiList';
import { fmtDateTime } from '../../utils/format';
import toast from 'react-hot-toast';
import styles from './AdminInvitesPanel.module.css';

const labels = {active:'Активно',used:'Использовано',expired:'Истекло',revoked:'Отозвано'};
const filters = [['active','Активные'],['used','Использованные'],['expired','Истёкшие'],['revoked','Отозванные'],['all','Все приглашения']];

export default function AdminInvitesPanel() {
  useLanguage();
  const canCleanup = useAppStore(s=>Boolean(s.me?.can_manage_roles));
  const [filter,setFilter] = useState('active');
  const [ttl,setTtl] = useState(168);
  const [busy,setBusy] = useState(false);
  const path = `/admin/invites?status=${filter}&limit=30`;
  const {page,error,more,reload,loadMore} = usePagedApiList(path,'invites');

  async function create() {
    if (busy) return;
    setBusy(true);
    try {
      await api('/admin/invites','POST',{ttl_hours:ttl});
      setFilter('active'); reload();
      toast.success(tr('Инвайт создан'));
    } catch (e) { toast.error(e.message); }
    finally { setBusy(false); }
  }
  async function revoke(invite) {
    if (busy || !window.confirm(tr('Отозвать приглашение? Код перестанет работать.'))) return;
    setBusy(true);
    try {
      const data = await api(`/admin/invites/${invite.id}/revoke`,'PATCH');
      toast.success(tr(data.status === 'revoked' ? 'Приглашение отозвано' : 'Приглашение уже не активно'));
      reload();
    } catch (e) { toast.error(e.message); }
    finally { setBusy(false); }
  }
  async function remove(invite) {
    if (busy || invite.status === 'active' || !window.confirm(tr('Удалить завершённое приглашение? Аккаунт и история останутся.'))) return;
    setBusy(true);
    try {
      await api(`/admin/invites/${invite.id}`, 'DELETE');
      reload();
      toast.success(tr('Приглашение удалено'));
    } catch (e) { toast.error(e.message); }
    finally { setBusy(false); }
  }
  async function cleanup() {
    const status = ['used','expired','revoked'].includes(filter) ? filter : 'inactive';
    const question = {used:'Удалить все использованные приглашения?',expired:'Удалить все истёкшие приглашения?',revoked:'Удалить все отозванные приглашения?',inactive:'Удалить все завершённые приглашения?'};
    if (busy || !window.confirm(tr(question[status]) + ' ' + tr('Аккаунты, история и активные приглашения останутся.'))) return;
    setBusy(true);
    try {
      const result = await api('/admin/invites/cleanup','POST',{status});
      reload();
      toast.success(tr('Удалено приглашений: {}',result.deleted));
    } catch (e) { toast.error(e.message); }
    finally { setBusy(false); }
  }
  async function copy(code) {
    if (!code) return;
    try { await navigator.clipboard.writeText(code); toast.success(tr('Скопировано')); }
    catch { window.prompt(tr('Скопируй код:'),code); }
  }
  return <section className={styles.panel} aria-label={tr('Управление приглашениями')}>
    <h3>{tr('Приглашения')}</h3>
    <p className={styles.hint}>{tr('Одно приглашение позволяет зарегистрировать один аккаунт. Отзыв и истечение срока делают код недействительным.')}</p>
    <div className={styles.create}>
      <label>{tr('Срок действия')}
        <select value={ttl} onChange={event=>setTtl(Number(event.target.value))}>
          <option value={24}>{tr('24 часа')}</option><option value={168}>{tr('7 дней')}</option><option value={720}>{tr('30 дней')}</option>
        </select>
      </label>
      <button type="button" className={styles.primary} onClick={create} disabled={busy}>{tr('Создать инвайт')}</button>
    </div>
    <div className={styles.toolbar}>
      <select aria-label={tr('Состояние приглашений')} value={filter} onChange={event=>setFilter(event.target.value)}>
        {filters.map(([id,label])=><option key={id} value={id}>{tr(label)}</option>)}
      </select>
      <button type="button" onClick={reload}>{tr('Обновить список')}</button>
    </div>
    {canCleanup && filter !== 'active' && <div className={styles.cleanup}>
      <button type="button" className={styles.danger} disabled={busy || !page?.invites.length} onClick={cleanup}>{tr('Очистить завершённые')}</button>
      <small>{tr('В выбранном фильтре; активные приглашения и аккаунты не удаляются.')}</small>
    </div>}
    {error ? <div role="alert" className={styles.empty}>{error}<button onClick={reload}>{tr('Повторить')}</button></div>
      : !page ? <div role="status" className={styles.empty}>{tr('Загрузка...')}</div>
      : <section aria-label={tr('Список приглашений')} className={styles.list}>
        {!page.invites.length && <div className={styles.empty}>{tr('Нет приглашений')}</div>}
        {page.invites.map(invite => <article data-invite-id={invite.id} key={invite.id} className={styles.card}>
          <div className={styles.row}><strong>{invite.code ? <code>{invite.code}</code> : `#${invite.id}`}</strong>
            <span className={styles.status} data-status={invite.status}>{tr(labels[invite.status])}</span></div>
          <small>{invite.created_at ? tr('Создано: {}',fmtDateTime(invite.created_at)) : tr('Дата создания неизвестна')}</small>
          <small>{invite.expires_at ? tr('Действует до: {}',fmtDateTime(invite.expires_at)) : tr('Без срока (старый код)')}</small>
          {invite.created_by_username && <small>{tr('Создал: {}',invite.created_by_username)}</small>}
          {invite.used_by_username && <small>{tr('Использовал: {}',invite.used_by_username)}</small>}
          {invite.used_at && <small>{tr('Использовано: {}',fmtDateTime(invite.used_at))}</small>}
          {invite.revoked_at && <small>{tr('Отозвано: {}',fmtDateTime(invite.revoked_at))}</small>}
          {invite.status === 'active' && <div className={styles.actions}>
            <button type="button" onClick={()=>copy(invite.code)}>{tr('Скопировать код')}</button>
            <button type="button" className={styles.danger} disabled={busy} onClick={()=>revoke(invite)}>{tr('Отозвать')}</button>
          </div>}
          {canCleanup && invite.status !== 'active' && <button type="button" className={styles.danger} disabled={busy} onClick={()=>remove(invite)}>{tr('Удалить приглашение')}</button>}
        </article>)}
        {page.next_cursor != null && <button type="button" onClick={loadMore} disabled={more}>{tr(more ? 'Загрузка...' : 'Показать ещё')}</button>}
      </section>}
  </section>;
}
