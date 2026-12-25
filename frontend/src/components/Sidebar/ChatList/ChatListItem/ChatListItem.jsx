import { tr, useLanguage } from '../../../../i18n';
import { Avatar } from '../../../PrivateImage';
import { initials } from '../../../../utils/format';
import { groupIcon, groupKind } from '../../../../utils/chatPresentation';
import { getAvatarColor } from '../../../../utils/avatarColor';
import useAppStore from '../../../../store/useAppStore';
import styles from './ChatListItem.module.css';

export default function ChatListItem({
  type, channel, archived, avatarUrl, name, isOnline, lastMessage, mediaId, fileName, time, hasUnread, isActive, onClick,
}) {
  const language = useLanguage();
  const customEmojis = useAppStore(s => s.customEmojis);

  const formatLastMessage = (text) => {
    if (!text || !text.trim()) return null;
    const parts = text.split(/(:[a-zA-Z0-9_]+:)/g);
    return parts.map((part, i) => {
      if (part.startsWith(':') && part.endsWith(':')) {
        const code = part.slice(1, -1);
        const found = customEmojis.find((e) => e.shortcode === code);
        if (found) {
          return <img key={i} src={found.url} style={{ height: 16, width: 16, verticalAlign: 'middle', objectFit: 'contain', margin: '0 1px' }} alt={part} />;
        }
      }
      return part;
    });
  };

  const renderSubText = () => {
    if (lastMessage && lastMessage.trim() !== '') {
      return formatLastMessage(lastMessage);
    }
    if (fileName) return "📎 " + fileName;
    if (mediaId) return tr("🖼 Фотография");
    if (channel) return groupKind(channel);
    return type === 'group' ? groupKind(null) : tr("Напишите первым...");
  };

  function formatTime(dateString) {
    if (!dateString) return '';
    const date = new Date(dateString);
    const now = new Date();
    const isToday = date.toDateString() === now.toDateString();
    if (isToday) {
      return date.toLocaleTimeString(language, { hour: '2-digit', minute: '2-digit' });
    }
    return date.toLocaleDateString(language, { day: '2-digit', month: '2-digit' });
  }

  return (
    <button type="button" data-archived={archived || undefined} data-channel={channel ? "true" : undefined} aria-current={isActive ? "true" : undefined}
      className={`${styles.item} ${isActive ? styles.active : ''} ${hasUnread ? styles.unread : ''}`}
      onClick={onClick}
    >
      <div className={styles.avatarWrap}>
        <div
          className={`${styles.avatar} ${type === 'group' ? styles.group : ''}`}
          style={type !== 'group' ? { background: getAvatarColor(name) } : {}}
        >
          <Avatar path={avatarUrl}>{type === 'group' ? groupIcon(channel) : initials(name)}</Avatar>
        </div>
        {isOnline && <div className={styles.onlineDot} />}
      </div>

      <div className={styles.info}>
        <div className={styles.top}>
          <div className={styles.name}>{channel ? `# ${name}` : name}</div>
          <div className={styles.meta}>
            {hasUnread && <div className={styles.unreadDot} />}
            <div className={styles.time}>{formatTime(time)}</div>
          </div>
        </div>
        <div className={styles.sub}>{renderSubText()}</div>
      </div>
    </button>
  );
}