import { useEffect, useState } from 'react';
import { tr,useLanguage } from '../../i18n';
import { api } from '../../services/api';
import useAppStore from '../../store/useAppStore';
import { usePagedApiList } from '../../hooks/usePagedApiList';
import { fmtDateTime } from '../../utils/format';
import PasswordRecoveryForm from './PasswordRecoveryForm';
import toast from 'react-hot-toast';
import styles from './AdminInvitesPanel.module.css';

const ACTIVATION_ERRORS = {
  'Cannot deactivate the server administrator':'Нельзя деактивировать администратора сервера',
  'Transfer channel ownership before deactivating the account':'Передайте владение каналами перед деактивацией аккаунта',
  'Appoint another active group administrator before deactivating the account':'Назначьте другого активного администратора группы перед деактивацией аккаунта',
  'Membership changed; retry':'Членство изменилось. Повторите попытку.',
  'Demote administrator before deactivating the account':'Сначала снимите права администратора',
  'Cannot promote an inactive account':'Нельзя назначить администратором деактивированный аккаунт',
  'Cannot change the primary administrator role':'Роль основного администратора изменить нельзя',
  "Only the primary administrator can revoke another administrator's sessions":'Только основной администратор может завершить сеансы другого администратора',
};

export default function AdminUsersPanel() {
  useLanguage();
  const canManageRoles = useAppStore(s => Boolean(s.me?.can_manage_roles));
  const [query,setQuery] = useState('');
  const [term,setTerm] = useState('');
  const [filter,setFilter] = useState('all');
  const [busy,setBusy] = useState(false);
  const [resetTarget,setResetTarget] = useState(null);
  useEffect(() => {
    const timer=setTimeout(()=>setTerm(query.trim()),300);
    return () => clearTimeout(timer);
  },[query]);
  const path = `/admin/users?status=${filter}&q=${encodeURIComponent(term)}&limit=30`;
  const {page,error,more,reload,loadMore} = usePagedApiList(path,'users');

  async function toggle(user) {
    if (busy || user.is_admin) return;
    const active = !user.is_active;
    if (!active && !window.confirm(tr('Деактивировать {}? Все его сессии завершатся, история и членство сохранятся.',user.username))) return;
    setBusy(true);
    try {
      await api(`/admin/users/${user.id}/active`,'PATCH',{active});
      reload();
      toast.success(tr(active ? 'Аккаунт активирован' : 'Аккаунт деактивирован'));
    } catch (e) { toast.error(tr(ACTIVATION_ERRORS[e.message] ?? e.message)); }
    finally { setBusy(false); }
  }
  async function revokeSessions(user) {
    if (busy || user.is_primary_admin || user.is_admin && !canManageRoles || !user.is_active || !window.confirm(tr('Завершить все сеансы {}? Аккаунт останется активным.',user.username))) return;
    setBusy(true);
    try {
      await api(`/admin/users/${user.id}/revoke-sessions`,'POST');
      toast.success(tr('Сеансы пользователя завершены'));
    } catch (e) { toast.error(e.message); }
    finally { setBusy(false); }
  }
  async function changeRole(user) {
    if (busy || !canManageRoles || user.is_primary_admin || !user.is_active) return;
    const promote = !user.is_admin;
    const question = promote ? 'Назначить {} администратором сервера? Он сможет управлять приглашениями и обычными аккаунтами.' : 'Снять права администратора у {}? Аккаунт и история останутся.';
    if (!window.confirm(tr(question,user.username))) return;
    setBusy(true);
    try {
      await api(`/admin/users/${user.id}/role`,'PATCH',{role:promote ? 'admin' : 'member'});
      reload();
      toast.success(tr(promote ? 'Администратор назначен' : 'Права администратора сняты'));
    } catch (e) { toast.error(tr(ACTIVATION_ERRORS[e.message] ?? e.message)); }
    finally { setBusy(false); }
  }
  return <section className={styles.panel} aria-label={tr('Управление пользователями')}>
    <h3>{tr('Пользователи')}</h3>
    <p className={styles.hint}>{tr('Деактивация отключает доступ и завершает сессии, но сохраняет сообщения, файлы и членство.')}</p>
    {resetTarget && <PasswordRecoveryForm key={resetTarget.id} user={resetTarget} onClose={()=>setResetTarget(null)}/>}
    <input className={styles.search} aria-label={tr('Поиск пользователей')} placeholder={tr('Поиск пользователей')} value={query} maxLength={64} onChange={event=>setQuery(event.target.value)} />
    <div className={styles.toolbar}>
      <select aria-label={tr('Состояние аккаунтов')} value={filter} onChange={event=>setFilter(event.target.value)}>
        <option value="all">{tr('Все пользователи')}</option><option value="active">{tr('Активные')}</option><option value="inactive">{tr('Деактивированные')}</option>
      </select>
      <button type="button" onClick={reload}>{tr('Обновить список')}</button>
    </div>
    {error ? <div role="alert" className={styles.empty}>{error}<button onClick={reload}>{tr('Повторить')}</button></div>
      : !page ? <div role="status" className={styles.empty}>{tr('Загрузка...')}</div>
      : <section aria-label={tr('Список пользователей')} className={styles.list}>
        {!page.users.length && <div className={styles.empty}>{tr('Пользователи не найдены')}</div>}
        {page.users.map(user=><article key={user.id} data-account-id={user.id} className={styles.card}>
          <div className={styles.row}><strong>{user.username}</strong><span className={styles.status} data-status={user.is_active ? 'active' : 'inactive'}>{tr(user.is_active ? 'Активен' : 'Деактивирован')}</span></div>
          <small>{user.is_primary_admin ? tr('Основной администратор') : user.is_admin ? tr('Администратор сервера') : tr('Идентификатор: {}',user.id)}</small>
          {user.deactivated_at && <small>{tr('Деактивирован: {}',fmtDateTime(user.deactivated_at))}</small>}
          {!user.is_admin && <div className={styles.actions}>
            {user.is_active && <button type="button" disabled={busy} onClick={()=>revokeSessions(user)}>{tr('Завершить сеансы')}</button>}
            <button type="button" className={user.is_active ? styles.danger : ''} disabled={busy}
              onClick={()=>toggle(user)}>{tr(user.is_active ? 'Деактивировать' : 'Активировать')}</button>
          </div>}
          {canManageRoles && !user.is_admin && user.is_active && <button type="button" disabled={busy || Boolean(resetTarget)}
            onClick={()=>setResetTarget(user)}>{tr("Восстановить пароль")}</button>}
          {canManageRoles && !user.is_primary_admin && user.is_active && <div className={styles.actions}>
            {user.is_admin && <button type="button" disabled={busy} onClick={()=>revokeSessions(user)}>{tr('Завершить сеансы')}</button>}
            <button type="button" disabled={busy} className={user.is_admin ? styles.danger : ''} onClick={()=>changeRole(user)}>{tr(user.is_admin ? 'Снять роль администратора' : 'Назначить администратором')}</button>
          </div>}
        </article>)}
        {page.next_cursor != null && <button disabled={more} onClick={loadMore}>{tr(more ? 'Загрузка...' : 'Показать ещё')}</button>}
      </section>}
  </section>;
}
