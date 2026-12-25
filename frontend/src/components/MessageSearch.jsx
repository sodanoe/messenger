import { useEffect, useRef, useState } from 'react';
import { tr, useLanguage } from '../i18n';
import { api } from '../services/api';
import useAppStore from '../store/useAppStore';
import { fmtTime } from '../utils/format';
import styles from './MessageSearch.module.css';
import toast from 'react-hot-toast';

// Key the results on the actual query/scope so obsolete requests can't render
// results under a different query, even during the debounce.
export default function MessageSearch({ query, chatId = null, onOpen }) {
  useLanguage();
  const q = query.trim();
  if (!q) return <div className={styles.empty}>{tr('Введите текст для поиска сообщений')}</div>;
  return <SearchResults key={JSON.stringify([chatId,q])} q={q} chatId={chatId} onOpen={onOpen} />;
}

function SearchResults({ q, chatId, onOpen }) {
  const chats = useAppStore(s => s.chats);
  const [results,setResults] = useState([]);
  const [cursor,setCursor] = useState(null);
  const [loading,setLoading] = useState(true);
  const [error,setError] = useState('');
  const [scanned,setScanned] = useState(0);
  const [busy,setBusy] = useState(false);
  const request = useRef(null), action = useRef(null);
  const failedCursor = useRef(null);
  async function load(next = null) {
    if (request.current) return;
    const controller = new AbortController(); request.current = controller;
    setLoading(true); setError('');
    try {
      const page = await api('/search/messages','POST',{q,chat_id:chatId,cursor:next},true,controller.signal);
      if (controller.signal.aborted) return;
      setResults(previous => [...new Map([...previous,...page.results].map(item => [item.message_id,item])).values()]);
      setCursor(page.next_cursor ?? null);
      setScanned(previous => previous + page.scanned);
    } catch (e) {
      if (!controller.signal.aborted) { failedCursor.current = next; setError(e.message || tr('Ошибка поиска')); }
    } finally { if (request.current === controller) { request.current = null; setLoading(false); } }
  }
  useEffect(() => {
    const timer = setTimeout(() => load(), 450);
    return () => { clearTimeout(timer); request.current?.abort(); request.current = null; action.current?.abort(); action.current = null; };
    // This component is remounted for each query/scope.
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, []);
  async function open(item) {
    if (action.current) return;
    const controller = new AbortController(); action.current = controller; setBusy(true);
    try { await onOpen(item,controller.signal); }
    catch (e) { if (!controller.signal.aborted) toast.error(e.message); }
    finally { if (action.current === controller) { action.current = null; setBusy(false); } }
  }
  return <section className={styles.results} aria-label={tr('Результаты поиска сообщений')} aria-busy={loading}>
    {results.map(item => <button key={item.message_id} disabled={busy} type="button" className={styles.item} onClick={() => open(item)}>
      <span className={styles.top}><strong>{chats.find(chat => chat.id === item.chat_id)?.name || item.chat_name || tr('Чат')}</strong><time>{fmtTime(item.created_at)}</time></span>
      <span className={styles.sender}>{item.sender_username}{item.thread_root_id ? ' · '+tr('Тред') : ''}</span>
      <span className={styles.preview}>{item.excerpt}</span>
    </button>)}
    {loading && <div role="status" className={styles.empty}>{tr('Поиск...')}</div>}
    {!loading && error && <div role="alert" className={styles.empty}>{error}<button className={styles.more} onClick={() => load(failedCursor.current)}>{tr('Повторить')}</button></div>}
    {!loading && !error && !results.length && <div className={styles.empty}>{tr(cursor == null ? 'Ничего не найдено' : 'В проверенных сообщениях совпадений нет')}</div>}
    {scanned > 0 && <div className={styles.summary}>{tr('Проверено сообщений: {}', scanned)}</div>}
    {!loading && !error && cursor != null && <button className={styles.more} onClick={() => load(cursor)}>{tr('Продолжить поиск')}</button>}
  </section>;
}
