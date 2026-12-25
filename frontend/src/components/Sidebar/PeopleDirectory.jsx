import { tr } from '../../i18n';
import { usePeopleDirectory } from '../../hooks/usePeopleDirectory';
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
      <span className={styles.contactName}>{user.username}{user.is_bot && ' · '+tr('Бот')}</span>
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
  const { users, nextCursor, loading, error, retry, loadMore } = usePeopleDirectory(query);

  // With a term, matching direct dialogs are already listed above, including
  // closed dialogs. With no term, the directory is the main view.
  const visible = users.filter(user => !query || !directByUser.has(user.id));

  return <section aria-label={tr('Каталог сотрудников')} aria-busy={loading}>
    <div className={styles.sectionLabel}>{tr('Каталог сотрудников')}</div>
    {visible.map(user => {
      const direct = directByUser.get(user.id);
      return <PersonRow key={user.id} user={direct || user} existing={Boolean(direct)}
        disabled={disabled} onClick={() => direct ? onOpenExisting(direct) : onSelect(user)}/>;
    })}
    {loading && <div role="status" className={styles.searchEmpty}>{tr('Поиск...')}</div>}
    {!loading && error && <div role="alert" className={styles.searchEmpty}>
      {tr('Не удалось загрузить каталог')} <button type="button" onClick={retry}>{tr('Повторить')}</button>
    </div>}
    {!loading && !error && !visible.length && !nextCursor && <div className={styles.searchEmpty}>{tr('Ничего не найдено')}</div>}
    {!loading && !error && nextCursor && <button className={styles.directoryMore} type="button" onClick={loadMore}>{tr('Ещё сотрудники')}</button>}
  </section>;
}
