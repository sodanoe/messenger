import { useEffect, useState } from 'react';
import { tr,useLanguage } from '../../i18n';
import { api } from '../../services/api';
import { useAdminPagedList } from '../../hooks/useAdminPagedList';
import { fmtDateTime } from '../../utils/format';
import toast from 'react-hot-toast';
import styles from './AdminInvitesPanel.module.css';

const ACTIVATION_ERRORS = {
  'Cannot deactivate the server administrator':'Нельзя деактивировать администратора сервера',
  'Transfer channel ownership before deactivating the account':'Передайте владение каналами перед деактивацией аккаунта',
  'Appoint another active group administrator before deactivating the account':'Назначьте другого активного администратора группы перед деактивацией аккаунта',
  'Membership changed; retry':'Членство изменилось. Повторите попытку.',
};

export default function AdminUsersPanel() {
  useLanguage();
  const [query,setQuery] = useState('');
  const [term,setTerm] = useState('');
  const [filter,setFilter] = useState('all');
  const [busy,setBusy] = useState(false);
  useEffect(() => {
    const timer=setTimeout(()=>setTerm(query.trim()),300);
    return () => clearTimeout(timer);
  },[query]);
  const path = `/admin/users?status=${filter}&q=${encodeURIComponent(term)}&limit=30`;
  const {page,error,more,reload,loadMore} = useAdminPagedList(path,'users');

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
  return <section className={styles.panel} aria-label={tr('Управление пользователями')}>
    <h3>{tr('Пользователи')}</h3>
    <p className={styles.hint}>{tr('Деактивация отключает доступ и завершает сессии, но сохраняет сообщения, файлы и членство.')}</p>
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
          <small>{user.is_admin ? tr('Администратор сервера') : tr('Идентификатор: {}',user.id)}</small>
          {user.deactivated_at && <small>{tr('Деактивирован: {}',fmtDateTime(user.deactivated_at))}</small>}
          {!user.is_admin && <button type="button" className={user.is_active ? styles.danger : ''} disabled={busy}
            onClick={()=>toggle(user)}>{tr(user.is_active ? 'Деактивировать' : 'Активировать')}</button>}
        </article>)}
        {page.next_cursor != null && <button disabled={more} onClick={loadMore}>{tr(more ? 'Загрузка...' : 'Показать ещё')}</button>}
      </section>}
  </section>;
}
