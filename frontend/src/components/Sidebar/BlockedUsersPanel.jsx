import { useEffect, useState } from 'react';
import { tr, useLanguage } from '../../i18n';
import useAppStore from '../../store/useAppStore';
import { getBlockedUsers, setUserBlocked } from '../../services/contacts';
import toast from 'react-hot-toast';
import styles from './Sidebar.module.css';

export default function BlockedUsersPanel() {
  useLanguage();
  const revision = useAppStore(s => s.contactRevision);
  const [page, setPage] = useState(null);
  const [retry, setRetry] = useState(0);
  const [busy, setBusy] = useState(null);

  useEffect(() => {
    const controller = new AbortController();
    getBlockedUsers(controller.signal)
      .then(users => { if (!controller.signal.aborted) setPage({ revision, retry, users }); })
      .catch(() => { if (!controller.signal.aborted) setPage({ revision, retry, error: true }); });
    return () => controller.abort();
  }, [revision, retry]);

  const result = page?.revision === revision && page?.retry === retry ? page : null;

  async function unblock(user) {
    if (busy !== null || !confirm(tr('Разблокировать {}?', user.username))) return;
    setBusy(user.user_id);
    try {
      await setUserBlocked(user.user_id, false);
      toast.success(tr('{} разблокирован', user.username));
    } catch (error) {
      toast.error(error.message);
    } finally {
      setBusy(null);
    }
  }

  return <section className={`${styles.blockedUsers} ${styles.securitySection}`} data-security-part="blocked" aria-label={tr('Заблокированные пользователи')} aria-busy={!result}>
    <h3 className={styles.securitySectionTitle}>{tr('Заблокированные пользователи')}</h3>
    {!result && <p role="status">{tr('Загрузка…')}</p>}
    {result?.error && <p role="alert">{tr('Не удалось загрузить список блокировок')} <button type="button" onClick={() => setRetry(value => value + 1)}>{tr('Повторить')}</button></p>}
    {result?.users?.length === 0 && <p>{tr('Нет заблокированных пользователей')}</p>}
    {result?.users?.map(user => <div key={user.user_id} className={styles.blockedUser}>
      <span>@{user.username}</span>
      <button type="button" aria-label={tr('Разблокировать пользователя {}', user.username)}
        disabled={busy !== null} onClick={() => unblock(user)}>{tr('Разблокировать')}</button>
    </div>)}
  </section>;
}
