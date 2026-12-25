import { tr } from '../../../i18n';
import useAppStore from '../../../store/useAppStore';
import { listMentions } from '../../../services/mentions';
import { fmtTime } from '../../../utils/format';
import Inbox from '../Inbox/Inbox';

export default function MentionInbox({ onClose, onOpen }) {
  const revision = useAppStore(s => s.mentionRevision);
  const chats = useAppStore(s => s.chats);
  return <Inbox title="Упоминания" emptyLabel="Упоминаний пока нет" moreLabel="Ещё упоминания"
    fetchPage={listMentions} itemsField="mentions" keyField="message_id" revision={revision} onClose={onClose} onOpen={onOpen}
    renderItem={(item, styles) => <>
      <span className={styles.top}><strong>{chats.find(chat => chat.id === item.chat_id)?.name || item.chat_name || item.sender_username || tr('Чат')}</strong><time>{fmtTime(item.created_at)}</time></span>
      <span className={styles.sender}>{item.sender_username}{item.thread_root_id ? ' · ' + tr('Тред') : ''}</span>
      <span className={styles.preview}>{item.content_preview || tr('Фото')}</span>
      {!item.read && <small>{tr('Не прочитано')}</small>}
    </>} />;
}
