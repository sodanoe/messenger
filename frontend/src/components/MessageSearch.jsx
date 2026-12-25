import { useEffect, useRef, useState } from 'react';
import { tr, useLanguage } from '../i18n';
import { api } from '../services/api';
import useAppStore from '../store/useAppStore';
import { fmtDateTime } from '../utils/format';
import { buildSearchFilters } from '../utils/searchFilters';
import styles from './MessageSearch.module.css';
import toast from 'react-hot-toast';

const EMPTY_FILTERS = {sender:'',from:'',to:'',attachment:'',conversation:''};

// Key on the actual criteria and scope, so a response from an earlier
// query cannot render under a new filter, even during the debounce.
export default function MessageSearch({ query, chatId = null, onOpen }) {
  useLanguage();
  const chats = useAppStore(s => s.chats);
  const [expanded,setExpanded] = useState(false);
  const [criteria,setCriteria] = useState(EMPTY_FILTERS);
  const q = query.trim();
  const {filters,invalid} = buildSearchFilters(criteria);
  const scope = chatId ?? (criteria.conversation ? Number(criteria.conversation) : null);
  const count = Object.keys(filters).length + Number(chatId == null && Boolean(criteria.conversation));
  const canSearch = !invalid && Boolean(q || count);
  const set = (key, value) => setCriteria(previous => ({...previous,[key]:value}));
  return <div className={styles.search}>
    <div className={styles.filterBar}>
      <button type="button" className={styles.filterButton} aria-expanded={expanded} onClick={() => setExpanded(value=>!value)}>
        {tr("Фильтры")}{count > 0 && <span className={styles.filterCount}>{count}</span>} <span aria-hidden="true">{expanded ? '⌃' : '⌄'}</span>
      </button>
      {count > 0 && <button type="button" className={styles.clear} onClick={() => setCriteria(EMPTY_FILTERS)}>{tr("Сбросить фильтры")}</button>}
    </div>
    {expanded && <div className={styles.filters}>
      {chatId == null && <label>{tr("В чате")}
        <select aria-label={tr("В чате")} value={criteria.conversation} onChange={event => set("conversation",event.target.value)}>
          <option value="">{tr("Все чаты")}</option>
          {chats.filter(chat => !chat.draft).map(chat => <option key={chat.id} value={chat.id}>{chat.name || tr("Чат")}</option>)}
        </select>
      </label>}
      <label>{tr("Автор сообщения")}
        <input value={criteria.sender} placeholder="@username" maxLength={64} onChange={event => set("sender",event.target.value)} />
      </label>
      <div className={styles.dates}>
        <label>{tr("С даты")}<input type="date" value={criteria.from} onChange={event => set("from",event.target.value)} /></label>
        <label>{tr("По дату")}<input type="date" value={criteria.to} onChange={event => set("to",event.target.value)} /></label>
      </div>
      <label>{tr("Вложения")}
        <select aria-label={tr("Вложения")} value={criteria.attachment} onChange={event => set("attachment",event.target.value)}>
          <option value="">{tr("Любые сообщения")}</option>
          <option value="any">{tr("С вложениями")}</option>
          <option value="image">{tr("Только изображения")}</option>
          <option value="file">{tr("Только файлы")}</option>
          <option value="none">{tr("Без вложений")}</option>
        </select>
      </label>
    </div>}
    {invalid ? <div role="alert" className={styles.empty}>{tr("Проверьте диапазон дат")}</div>
      : canSearch ? <SearchResults key={JSON.stringify([scope,q,filters])} q={q} chatId={scope} filters={filters} onOpen={onOpen} />
      : <div className={styles.empty}>{tr('Введите текст для поиска сообщений')} · {tr("или выберите фильтр")}</div>}
  </div>;
}

function SearchResults({ q, chatId, filters, onOpen }) {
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
      const page = await api('/search/messages','POST',{q,chat_id:chatId,cursor:next,...filters},true,controller.signal);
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
      <span className={styles.top}><strong>{chats.find(chat => chat.id === item.chat_id)?.name || item.chat_name || tr('Чат')}</strong><time>{fmtDateTime(item.created_at)}</time></span>
      <span className={styles.sender}>{item.sender_username}{item.thread_root_id ? ' · '+tr('Тред') : ''}</span>
      <span className={styles.preview}>{item.excerpt || (item.attachment_kind === 'image' ? tr("Фото") : item.file_name || '—')}</span>
      {item.file_name && item.excerpt !== item.file_name && <small className={styles.attachment}>📎 {item.file_name}</small>}
    </button>)}
    {loading && <div role="status" className={styles.empty}>{tr('Поиск...')}</div>}
    {!loading && error && <div role="alert" className={styles.empty}>{error}<button className={styles.more} onClick={() => load(failedCursor.current)}>{tr('Повторить')}</button></div>}
    {!loading && !error && !results.length && <div className={styles.empty}>{tr(cursor == null ? 'Ничего не найдено' : 'В проверенных сообщениях совпадений нет')}</div>}
    {scanned > 0 && <div className={styles.summary}>{tr('Проверено сообщений: {}', scanned)}</div>}
    {!loading && !error && cursor != null && <button className={styles.more} onClick={() => load(cursor)}>{tr('Продолжить поиск')}</button>}
  </section>;
}
