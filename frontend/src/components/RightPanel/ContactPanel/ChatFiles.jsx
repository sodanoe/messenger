import { useState, useEffect, useRef, useCallback } from 'react';
import { tr } from '../../../i18n';
import { api } from '../../../services/api';
import useAppStore from '../../../store/useAppStore';
import { fmtDateTime } from '../../../utils/format';
import FileAttachment from '../../FileAttachment';
import styles from './ChatFiles.module.css';

export default function ChatFiles({chatId,onJump}) {
  const revision = useAppStore(s => s.filesVersion);
  const [query, setQuery] = useState('');
  const [data, setData] = useState(null);
  const [loading,setLoading] = useState(true);
  const [error,setError] = useState('');
  const active = useRef(null);
  const q = query.trim();

  const load = useCallback(async (cursor = null) => {
    active.current?.abort();
    const controller = new AbortController();
    active.current = controller;
    setLoading(true); setError('');
    const params = new URLSearchParams({limit:'50'});
    if (q) params.set('q',q);
    if (cursor != null) params.set('cursor',String(cursor));
    try {
      const result = await api(`/chats/${chatId}/files?` + params, 'GET', null, true, controller.signal);
      if (controller.signal.aborted || active.current !== controller) return;
      setData(previous => ({
        q, cursor: result.next_cursor ?? null,
        items: [...new Map([...(cursor == null || previous?.q !== q ? [] : previous.items), ...result.files]
          .map(item => [item.message_id,item])).values()],
      }));
    } catch (e) { if (!controller.signal.aborted) setError(e.message); }
    finally { if (active.current === controller) { active.current = null; setLoading(false); } }
  }, [chatId,q]);

  useEffect(() => {
    const timer = setTimeout(() => load(),q ? 200 : 0);
    return () => {clearTimeout(timer); active.current?.abort(); active.current = null;};
  }, [load,revision,q]);

  const items = data?.q === q ? data.items : [];
  const pending = loading || data?.q !== q && !error;
  return <section className={styles.files} aria-label={tr("Файлы")}>
    <input type="search" className={styles.query} value={query} maxLength={128}
      placeholder={tr("Поиск по имени файла")} aria-label={tr("Поиск по имени файла")} onChange={event => setQuery(event.target.value)} />
    {error && <div role="alert" className={styles.empty}>{error}<button onClick={() => load()}>{tr("Повторить")}</button></div>}
    <div aria-busy={pending}>
      {items.map(item => <article key={item.message_id} className={styles.row}>
        <div className={styles.description}>
          <FileAttachment attachment={item.attachment}/>
          <small>{item.sender_username} · {fmtDateTime(item.created_at)}{item.thread_root_id != null && ' · ' + tr("Тред")}</small>
        </div>
        <button type="button" className={styles.jump} aria-label={tr("Перейти к сообщению")} title={tr("Перейти к сообщению")} onClick={() => onJump(item)}>↗</button>
      </article>)}
    </div>
    {!pending && !error && !items.length && <div className={styles.empty}>{tr(q ? "Файлы не найдены" : "Файлов пока нет")}</div>}
    {pending && <div className={styles.empty}>{tr("Загрузка…")}</div>}
    {!pending && !error && data?.cursor != null && <button className={styles.more} onClick={() => load(data.cursor)}>{tr("Ещё файлы")}</button>}
  </section>;
}
