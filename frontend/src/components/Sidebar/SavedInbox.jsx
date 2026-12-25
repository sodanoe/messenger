import { useState } from 'react';
import { tr } from '../../i18n';
import useAppStore from '../../store/useAppStore';
import { listSavedMessages, setMessageSaved } from '../../services/savedMessages';
import { fmtTime } from '../../utils/format';
import Inbox from './Inbox/Inbox';
import toast from 'react-hot-toast';

export default function SavedInbox({ onClose, onOpen }) {
  const revision = useAppStore(s => s.savedInboxRevision);
  const chats = useAppStore(s => s.chats);
  const [removing, setRemoving] = useState(null);
  async function remove(item) {
    if (removing != null) return;
    setRemoving(item.id);
    try { await setMessageSaved(item.chat_id, item.message_id, false); }
    catch (error) { toast.error(error.message); }
    finally { setRemoving(null); }
  }
  return <Inbox title="Сохранённые сообщения" emptyLabel="Сохранённых сообщений пока нет" moreLabel="Ещё сообщения"
    fetchPage={listSavedMessages} itemsField="messages" keyField="id" revision={revision} onClose={onClose} onOpen={onOpen}
    renderItem={(item, styles) => <>
      <span className={styles.top}><strong>{chats.find(chat => chat.id === item.chat_id)?.name || item.chat_name || tr("Чат")}</strong><time>{fmtTime(item.saved_at)}</time></span>
      <span className={styles.sender}>{item.sender_username}{item.thread_root_id != null && ' · ' + tr("Тред")}</span>
      <span className={styles.preview}>{item.content_preview || (item.has_media ? tr("Вложение") : '—')}</span>
    </>}
    renderActions={item => <button type="button" aria-label={tr("Убрать из сохранённых")} title={tr("Убрать из сохранённых")} disabled={removing != null} onClick={() => remove(item)}>✕</button>} />;
}
