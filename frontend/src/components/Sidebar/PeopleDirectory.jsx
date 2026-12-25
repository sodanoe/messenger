import { useCallback, useEffect, useRef, useState } from 'react';
import { tr } from '../../i18n';
import { listUsers } from '../../services/users';
import { Avatar } from '../PrivateImage';
import { initials } from '../../utils/format';
import { getAvatarColor } from '../../utils/avatarColor';
import styles from './Sidebar.module.css';

export function PersonRow({ user, existing, disabled, onClick }) {
  return <button type="button" className={styles.contactRow} onClick={onClick} disabled={disabled}>
    <span className={styles.contactAvatar} style={{ background:getAvatarColor(user.username) }}>
      <Avatar path={user.avatar_url}>{initials(user.username)}</Avatar>
    </span>
    <span className={styles.contactDetails}>
      <span className={styles.contactName}>{user.username}</span>
      <span className={styles.contactDetailsLine}>
        {user.id != null && <span className={styles.contactUsername}>@{user.username}</span>}
        {user.hidden && <span className={styles.badgePending}>{tr("Диалог закрыт")}</span>}
      </span>
    </span>
    {existing && user.is_online && <span className={styles.contactStatusOn}>{tr('в сети')}</span>}
    {!existing && <span className={styles.startChatHint}>{tr('Профиль')}</span>}
  </button>;
}

// Query changes remount this component: an obsolete response cannot render
// under the new term. Cursor pages are deduplicated and retain retry position.
export default function PeopleDirectory({ query, directByUser, disabled, onSelect, onOpenExisting }) {
  const [page, setPage] = useState(null);
  const [loading, setLoading] = useState(true);
  const [error, setError] = useState(false);
  const request = useRef(null);
  const failedCursor = useRef(null);

  const load = useCallback(async (cursor = null) => {
    if (request.current) return;
    const controller = new AbortController();
    request.current = controller;
    setLoading(true);
    setError(false);
    try {
      const result = await listUsers(query, cursor, controller.signal);
      if (controller.signal.aborted) return;
      setPage(previous => ({
        users: [...new Map([...(cursor == null ? [] : previous?.users || []), ...result.users].map(user => [user.id, user])).values()],
        next_cursor: result.next_cursor,
      }));
    } catch {
      if (!controller.signal.aborted) {
        failedCursor.current = cursor;
        setError(true);
      }
    } finally {
      if (request.current === controller) {
        request.current = null;
        setLoading(false);
      }
    }
  }, [query]);

  useEffect(() => {
    const timer = setTimeout(() => load(), query ? 250 : 0);
    return () => {
      clearTimeout(timer);
      request.current?.abort();
      request.current = null;
    };
  }, [load, query]);

  // With a term, matching direct dialogs are already listed above, including
  // closed dialogs. With no term, the directory is the main view.
  const visible = (page?.users || []).filter(user => !query || !directByUser.has(user.id));

  return <section aria-label={tr('Каталог сотрудников')} aria-busy={loading}>
    <div className={styles.sectionLabel}>{tr('Каталог сотрудников')}</div>
    {visible.map(user => {
      const direct = directByUser.get(user.id);
      return <PersonRow key={user.id} user={direct || user} existing={Boolean(direct)}
        disabled={disabled} onClick={() => direct ? onOpenExisting(direct) : onSelect(user)}/>;
    })}
    {loading && <div role="status" className={styles.searchEmpty}>{tr('Поиск...')}</div>}
    {!loading && error && <div role="alert" className={styles.searchEmpty}>
      {tr('Не удалось загрузить каталог')} <button type="button" onClick={() => load(failedCursor.current)}>{tr('Повторить')}</button>
    </div>}
    {!loading && !error && !visible.length && !page?.next_cursor && <div className={styles.searchEmpty}>{tr('Ничего не найдено')}</div>}
    {!loading && !error && page?.next_cursor && <button className={styles.directoryMore} type="button" onClick={() => load(page.next_cursor)}>{tr('Ещё сотрудники')}</button>}
  </section>;
}
