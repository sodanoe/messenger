import { useCallback, useEffect, useRef, useState } from 'react';
import { tr, useLanguage } from '../../../i18n';
import useAppStore from '../../../store/useAppStore';
import { listMentions } from '../../../services/mentions';
import { fmtTime } from '../../../utils/format';
import toast from 'react-hot-toast';
import styles from './MentionInbox.module.css';

export default function MentionInbox({ onClose, onOpen }) {
  useLanguage();
  const revision = useAppStore(s => s.mentionRevision);
  const chats = useAppStore(s => s.chats);
  const [items,setItems] = useState([]);
  const [cursor,setCursor] = useState(null);
  const [loading,setLoading] = useState(true);
  const [error,setError] = useState('');
  const [busy,setBusy] = useState(false);
  const request = useRef(null), action = useRef(null);
  const load = useCallback(async (next = null) => {
    request.current?.abort();
    const controller = new AbortController(); request.current = controller;
    setLoading(true); setError('');
    try {
      const page = await listMentions(next, controller.signal);
      if (controller.signal.aborted || request.current !== controller) return;
      setItems(previous => [...new Map([...(next == null ? [] : previous), ...page.mentions].map(item => [item.message_id,item])).values()]);
      setCursor(page.next_cursor ?? null);
    } catch (e) { if (!controller.signal.aborted) setError(e.message); }
    finally { if (request.current === controller) { request.current = null; setLoading(false); } }
  }, []);
  useEffect(() => {
    const timer = setTimeout(() => load(), 150);
    return () => { clearTimeout(timer); request.current?.abort(); request.current = null; };
  }, [load, revision]);
  useEffect(() => () => { action.current?.abort(); action.current = null; }, []);
  async function open(item) {
    if (action.current) return;
    const controller = new AbortController(); action.current = controller; setBusy(true);
    try { await onOpen(item, controller.signal); }
    catch (e) { if (!controller.signal.aborted) toast.error(e.message); }
    finally { if (action.current === controller) { action.current = null; setBusy(false); } }
  }
  return <section className={styles.inbox} aria-label={tr('Упоминания')}>
    <header><button title={tr('Назад к чатам')} onClick={onClose}>‹</button><h2>{tr('Упоминания')}</h2><button title={tr('Обновить')} onClick={() => load()} disabled={loading}>↻</button></header>
    <div className={styles.list} aria-busy={loading}>
      {error && <div role="alert" className={styles.empty}>{error}<button onClick={() => load()}>{tr('Повторить')}</button></div>}
      {items.map(item => <button key={item.message_id} type="button" className={`${styles.item} ${item.read ? '' : styles.unread}`} disabled={busy} onClick={() => open(item)}>
        <span className={styles.top}><strong>{chats.find(chat => chat.id === item.chat_id)?.name || item.chat_name || item.sender_username || tr('Чат')}</strong><time>{fmtTime(item.created_at)}</time></span>
        <span className={styles.sender}>{item.sender_username}{item.thread_root_id ? ` · ${tr('Тред')}` : ''}</span>
        <span className={styles.preview}>{item.content_preview || tr('Фото')}</span>
        {!item.read && <small>{tr('Не прочитано')}</small>}
      </button>)}
      {!loading && !items.length && !error && <div className={styles.empty}>{tr('Упоминаний пока нет')}</div>}
      {loading && <div className={styles.empty}>{tr('Загрузка…')}</div>}
      {!loading && cursor != null && !error && <button className={styles.more} onClick={() => load(cursor)}>{tr('Ещё упоминания')}</button>}
    </div>
  </section>;
}
