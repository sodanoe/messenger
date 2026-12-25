import { tr } from '../../../../i18n';
import useAppStore from '../../../../store/useAppStore';
import { Avatar } from '../../../PrivateImage';
import { initials } from '../../../../utils/format';
import { groupIcon } from '../../../../utils/chatPresentation';
import { getAvatarColor } from '../../../../utils/avatarColor';
import styles from './ChatListItem.module.css';

export default function ChatListItem({ id, type, channel, archived, avatarUrl, name, isOnline, hasUnread, isActive, onClick }) {
  const hasDraft = useAppStore(s => Boolean(s.drafts[id]));
  return (
    <button type="button" aria-description={hasDraft ? tr('Черновик') : undefined} data-draft={hasDraft || undefined} data-archived={archived || undefined} data-channel={channel ? "true" : undefined} aria-current={isActive ? "true" : undefined}
      className={[styles.item, isActive && styles.active, hasUnread && styles.unread].filter(Boolean).join(' ')}
      onClick={onClick}>
      {!channel && <div className={styles.avatarWrap}>
        <div className={styles.avatar + (type === 'group' ? ' ' + styles.group : '')}
          style={type !== 'group' ? { background: getAvatarColor(name) } : {}}>
          <Avatar path={avatarUrl}>{type === 'group' ? groupIcon(channel) : initials(name)}</Avatar>
        </div>
        {isOnline && <div className={styles.onlineDot} />}
      </div>}
      <div className={styles.info}>
        <div className={styles.top}>
          <div className={styles.name}>{channel ? '# ' + name : name}</div>
          {hasDraft && <span className={styles.draft} aria-hidden="true" title={tr('Черновик')}>✎</span>}
          {hasUnread && <div className={styles.unreadDot} />}
        </div>
      </div>
    </button>
  );
}
