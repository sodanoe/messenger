import { useRef, useState } from 'react';
import { tr } from '../../../i18n';
import { usePeopleDirectory } from '../../../hooks/usePeopleDirectory';
import { Avatar } from '../../PrivateImage';
import { initials } from '../../../utils/format';
import toast from 'react-hot-toast';
import styles from './GroupInfoModal.module.css';

function InviteResults({ query, memberIds, invite, busy }) {
  const { users, nextCursor, loading, error, retry, loadMore } = usePeopleDirectory(query);
  const available = users.filter(user => !memberIds.has(user.id));

  return <>
    <div className={styles.pickerList} aria-busy={loading}>
      {available.map(user => <button key={user.id} type="button" className={styles.pickerItem}
        aria-label={tr('Добавить пользователя {}', user.username)} disabled={busy !== null}
        onClick={() => invite(user)}>
        <span className={styles.avatar}><Avatar path={user.avatar_url}>{initials(user.username)}</Avatar></span>
        <span className={styles.pickerName}>{user.username}{user.is_bot && ' · '+tr('Бот')}</span>
        <span className={styles.addLabel}>{tr('+ добавить')}</span>
      </button>)}
      {loading && <span role="status" className={styles.pickerStatus}>{tr('Поиск...')}</span>}
      {!loading && !error && !available.length && !nextCursor && <span className={styles.pickerStatus}>{tr('Нет доступных сотрудников')}</span>}
      {error && <span role="alert" className={styles.pickerStatus}>{tr('Не удалось загрузить каталог')} <button type="button" onClick={retry}>{tr('Повторить')}</button></span>}
    </div>
    {!loading && !error && nextCursor && <button className={styles.pickerItem} type="button" onClick={loadMore}>{tr('Ещё сотрудники')}</button>}
  </>;
}

export default function MemberInvitePanel({ memberIds, onInvite }) {
  const [query, setQuery] = useState('');
  const [busy, setBusy] = useState(null);
  const pending = useRef(false);

  async function invite(user) {
    if (pending.current) return;
    pending.current = true;
    setBusy(user.id);
    try {
      await onInvite(user.id);
    } catch (error) {
      toast.error(error.message);
    } finally {
      pending.current = false;
      setBusy(null);
    }
  }

  return <section className={styles.invitePanel} aria-label={tr('Добавить сотрудников')}>
    <div className={styles.sectionTitle}>{tr('Добавить сотрудников')}</div>
    <input className={styles.inviteInput} type="search" maxLength={64} value={query}
      placeholder={tr('Найти сотрудника...')} aria-label={tr('Найти сотрудника...')} disabled={busy !== null}
      onChange={event => setQuery(event.target.value)} />
    <InviteResults key={query.trim()} query={query.trim()} memberIds={memberIds} invite={invite} busy={busy}/>
  </section>;
}
