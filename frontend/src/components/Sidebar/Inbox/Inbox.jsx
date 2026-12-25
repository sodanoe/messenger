import { useCallback, useEffect, useRef, useState } from 'react';
import { tr, useLanguage } from '../../../i18n';
import toast from 'react-hot-toast';
import styles from './Inbox.module.css';

export default function Inbox({ title, emptyLabel, moreLabel, fetchPage, itemsField, keyField, revision, onClose, onOpen, renderItem, renderActions, closeLabel = "Назад к чатам" }) {
  useLanguage();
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
      const page = await fetchPage(next, controller.signal);
      if (controller.signal.aborted || request.current !== controller) return;
      setItems(previous => [...new Map([...(next == null ? [] : previous), ...page[itemsField]].map(item => [item[keyField],item])).values()]);
      setCursor(page.next_cursor ?? null);
    } catch (e) { if (!controller.signal.aborted) setError(e.message); }
    finally { if (request.current === controller) { request.current = null; setLoading(false); } }
  }, [fetchPage, itemsField, keyField]);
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
  return <section className={styles.inbox} aria-label={tr(title)}>
    <header><button title={tr(closeLabel)} aria-label={tr(closeLabel)} onClick={onClose}>‹</button><h2>{tr(title)}</h2><button title={tr('Обновить')} onClick={() => load()} disabled={loading}>↻</button></header>
    <div className={styles.list} aria-busy={loading}>
      {error && <div role="alert" className={styles.empty}>{error}<button onClick={() => load()}>{tr('Повторить')}</button></div>}
      {items.map(item => {
        const button = <button key={item[keyField]} type="button" className={styles.item + (item.read === false ? ' ' + styles.unread : '')} disabled={busy} onClick={() => open(item)}>
          {renderItem(item, styles)}
        </button>;
        return renderActions ? <div key={item[keyField]} className={styles.itemRow}>{button}<div className={styles.itemActions}>{renderActions(item)}</div></div> : button;
      })}
      {!loading && !items.length && !error && <div className={styles.empty}>{tr(emptyLabel)}</div>}
      {loading && <div className={styles.empty}>{tr('Загрузка…')}</div>}
      {!loading && cursor != null && !error && <button className={styles.more} onClick={() => load(cursor)}>{tr(moreLabel)}</button>}
    </div>
  </section>;
}
