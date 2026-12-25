import { tr } from '../../i18n';
import useAppStore from '../../store/useAppStore';
import { listFollowedThreads } from '../../services/threads';
import { fmtTime } from '../../utils/format';
import Inbox from './Inbox/Inbox';

function preview(text, hasMedia) {
  return text || (hasMedia ? tr('Вложение') : '—');
}

export default function ThreadInbox({ onClose, onOpen }) {
  const revision = useAppStore(s => s.threadInboxRevision);
  const chats = useAppStore(s => s.chats);
  return <Inbox title="Мои треды" emptyLabel="Подписок на треды пока нет" moreLabel="Ещё треды"
    fetchPage={listFollowedThreads} itemsField="threads" keyField="root_id" revision={revision} onClose={onClose} onOpen={onOpen}
    renderItem={(item, styles) => <>
      <span className={styles.top}><strong>{chats.find(chat => chat.id === item.chat_id)?.name || item.chat_name || tr('Чат')}</strong><time>{fmtTime(item.created_at)}</time></span>
      <span className={styles.preview}>{item.root_preview == null ? tr('Исходное сообщение удалено') : preview(item.root_preview, item.root_has_media)}</span>
      <span className={styles.sender}>{tr('Ответов: {}', item.reply_count)}{item.sender_username && ' · ' + item.sender_username}</span>
      {item.unread_count > 0 && <span className={styles.unreadBadge} data-thread-unread={item.unread_count}>{tr("Новых ответов: {}", item.unread_count)}</span>}
      {item.reply_count > 0 && <span className={styles.preview}>{preview(item.last_preview, item.last_has_media)}</span>}
    </>} />;
}
