import { useCallback, useEffect, useState } from 'react';
import { tr } from '../../i18n';
import useAppStore from '../../store/useAppStore';
import { listPinnedMessages, setMessagePinned } from '../../services/pinnedMessages';
import { fmtTime } from '../../utils/format';
import Inbox from '../Sidebar/Inbox/Inbox';
import toast from 'react-hot-toast';
import styles from './PinnedPanel.module.css';

export default function PinnedPanel({chatId,onClose,onOpen}) {
  const revision = useAppStore(s => s.pinRevision);
  const [canModify, setCanModify] = useState(false);
  const [removing, setRemoving] = useState(null);
  const loadPage = useCallback(async (cursor, signal) => {
    const data = await listPinnedMessages(chatId,cursor,signal);
    if (!signal.aborted) setCanModify(data.can_modify);
    return data;
  }, [chatId]);
  useEffect(() => {
    const key = event => { if (event.key === 'Escape') onClose(); };
    document.addEventListener('keydown',key);
    return () => document.removeEventListener('keydown',key);
  }, [onClose]);
  async function remove(item) {
    if (removing != null) return;
    setRemoving(item.id);
    try { await setMessagePinned(chatId,item.message_id,false); }
    catch (error) { toast.error(error.message); }
    finally { setRemoving(null); }
  }
  return <div className={styles.panel} onTouchStart={event => event.stopPropagation()} onTouchEnd={event => event.stopPropagation()}>
    <Inbox title="Закреплённые сообщения" closeLabel="Закрыть" emptyLabel="Закреплённых сообщений пока нет" moreLabel="Ещё сообщения"
      fetchPage={loadPage} itemsField="messages" keyField="id" revision={revision} onClose={onClose} onOpen={onOpen}
      renderItem={(item, css) => <>
        <span className={css.top}><strong>{item.sender_username || tr("Неизвестный")}</strong><time>{fmtTime(item.pinned_at)}</time></span>
        <span className={css.preview}>{item.content_preview || (item.has_media ? tr("Вложение") : "—")}</span>
        <span className={css.sender}>{item.pinned_by_username && tr("Закрепил(а): {}", item.pinned_by_username)}{item.thread_root_id != null && ' · ' + tr("Тред")}</span>
      </>}
      renderActions={canModify ? item => <button type="button" aria-label={tr("Открепить сообщение")} title={tr("Открепить сообщение")} disabled={removing != null} onClick={() => remove(item)}>✕</button> : undefined}/>
  </div>;
}
