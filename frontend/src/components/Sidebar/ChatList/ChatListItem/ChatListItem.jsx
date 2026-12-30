import { tr } from '../../../../i18n';
import { useChatLongPress } from '../../../../hooks/useChatLongPress';
import useAppStore from '../../../../store/useAppStore';
import { Avatar } from '../../../PrivateImage';
import { initials } from '../../../../utils/format';
import { groupIcon } from '../../../../utils/chatPresentation';
import { getAvatarColor } from '../../../../utils/avatarColor';
import styles from './ChatListItem.module.css';

export default function ChatListItem({ id, type, channel, archived, avatarUrl, name, isOnline, hasUnread, muted, inactive, isActive, mentionBadge, onClick, onActions, onDragCategory,onDragCategoryEnd, actionsOpen = false }) {
  const hasDraft = useAppStore(s => Boolean(s.drafts[id]));
  const gesture=useChatLongPress(onActions,onClick);
  return (
    <div className={styles.row} data-chat-row={id} data-selected={isActive || undefined}>
    <button type="button" aria-description={[hasDraft && tr('Черновик'),muted && tr('Уведомления отключены'),inactive && tr('Аккаунт деактивирован'),mentionBadge && tr('Упоминания: {}',mentionBadge)].filter(Boolean).join(', ') || undefined} data-inactive={inactive || undefined} data-muted={muted || undefined} data-draft={hasDraft || undefined} data-archived={archived || undefined} data-channel={channel ? "true" : undefined} aria-current={isActive ? "true" : undefined}
      className={[styles.item, isActive && styles.active, hasUnread && styles.unread].filter(Boolean).join(' ')}
      {...gesture}>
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
          {inactive && <span className={styles.muted} title={tr("Аккаунт деактивирован")} aria-hidden="true">⊘</span>}
          {hasDraft && <span className={styles.draft} aria-hidden="true" title={tr('Черновик')}>✎</span>}
          {muted && <span className={styles.muted} aria-hidden="true" title={tr('Уведомления отключены')}>
            <svg width="13" height="13" viewBox="0 0 24 24" fill="none" stroke="currentColor" strokeWidth="1.7" strokeLinecap="round"><path d="M18 8a6 6 0 0 0-12 0c0 7-3 9-3 9h18s-3-2-3-9M9 21a3 3 0 0 0 6 0M2 2l20 20"/></svg>
          </span>}
          {mentionBadge ? <span className={styles.mentionBadge} aria-hidden="true" data-chat-mentions={mentionBadge}>{mentionBadge}</span> : hasUnread && <div className={styles.unreadDot} />}
        </div>
      </div>
    </button>
    {onDragCategory&&<button type="button" tabIndex={-1} aria-hidden="true" className={styles.dragHandle} draggable onDragStart={onDragCategory} onDragEnd={onDragCategoryEnd} title={tr("Перетащить в категорию")}>⠿</button>}
    <button type="button" className={styles.actionsButton} aria-haspopup="dialog"
      aria-expanded={actionsOpen} aria-label={tr("Действия чата: {}",name)} title={tr("Действия чата: {}",name)}
      onClick={onActions}>
      <svg width="18" height="18" viewBox="0 0 24 24" fill="currentColor" aria-hidden="true">
        <circle cx="5" cy="12" r="1.7"/><circle cx="12" cy="12" r="1.7"/><circle cx="19" cy="12" r="1.7"/>
      </svg>
    </button>
    </div>
  );
}
