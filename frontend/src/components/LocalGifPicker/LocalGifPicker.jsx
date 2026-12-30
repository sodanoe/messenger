import { useEffect, useRef, useState } from 'react';
import { tr } from '../../i18n';
import { clearLocalGifs, importLocalGif, listLocalGifs, markLocalGifUsed, removeLocalGif, selectLocalGif } from '../../utils/localGifCache';
import styles from './LocalGifPicker.module.css';

function GifTile({ item, onSelect, onRemove, disabled }) {
  const imageRef = useRef(null);
  useEffect(() => {
    const image = imageRef.current;
    const url = URL.createObjectURL(item.blob);
    if (image) image.src = url;
    return () => { if (image) image.removeAttribute('src'); URL.revokeObjectURL(url); };
  }, [item.blob]);
  return <div className={styles.tile}>
    <button type="button" className={styles.preview} disabled={disabled} onClick={onSelect}>
      <img ref={imageRef} alt="" />
      <span>{item.name}</span>
    </button>
    <button type="button" className={styles.remove} aria-label={tr('Удалить {}', item.name)} disabled={disabled} onClick={onRemove}>✕</button>
  </div>;
}

// The key prevents old-account async state and preview URLs from surviving an account change.
// onPick receives a real File for the normal composer attachment path; never
// sends or uploads itself. No provider search or external requests.
export default function LocalGifPicker(props) {
  if (!props.accountId) return null;
  return <AccountGifPicker key={props.accountId} {...props} />;
}
function AccountGifPicker({ accountId, onPick, onClose, disabled = false }) {
  const [rows, setRows] = useState([]);
  const [query, setQuery] = useState('');
  const [busy, setBusy] = useState(true);
  const [error, setError] = useState(false);
  const active = useRef(false);
  const disabledRef = useRef(disabled);
  const inFlight = useRef(false);
  useEffect(() => { disabledRef.current = disabled; }, [disabled]);
  const inputRef = useRef(null);
  useEffect(() => {
    active.current = true;
    let cancelled = false;
    listLocalGifs(accountId).then(items => { if (!cancelled) setRows(items); })
      .catch(() => { if (!cancelled) setError(true); })
      .finally(() => { if (!cancelled) setBusy(false); });
    return () => { cancelled = true; active.current = false; };
  }, [accountId]);
  async function mutate(action) {
    if (busy || disabled || inFlight.current) return;
    inFlight.current = true;
    setBusy(true);
    setError(false);
    try {
      await action();
      if (active.current) { const items = await listLocalGifs(accountId); if (active.current) setRows(items); }
    } catch { if (active.current) setError(true); }
    finally { inFlight.current = false; if (active.current) setBusy(false); }
  }
  const visible = rows.filter(row => row.name.toLocaleLowerCase().includes(query.trim().toLocaleLowerCase()));
  const unavailable = busy || disabled;
  return <section className={styles.picker} aria-label={tr('Мои GIF')}>
    <header className={styles.header}>
      <strong>{tr('Мои GIF')}</strong>
      <button type="button" onClick={onClose} aria-label={tr('Закрыть')}>✕</button>
    </header>
    <p className={styles.note}>{tr('Только GIF с этого устройства. Онлайн-поиск GIPHY находится в отдельном разделе.')}</p>
    <input type="search" className={styles.search} value={query} onChange={event => setQuery(event.target.value)} placeholder={tr('Поиск среди моих GIF')} aria-label={tr('Поиск среди моих GIF')} />
    <div className={styles.grid}>
      {visible.map(item => <GifTile key={item.id} item={item} disabled={unavailable}
        onSelect={() => mutate(async () => {
          const file = await selectLocalGif(accountId, item.id);
          if (file && active.current && !disabledRef.current) {
            onPick(file);
            await markLocalGifUsed(accountId, item.id);
          }
        })}
        onRemove={() => mutate(() => removeLocalGif(accountId, item.id))} />)}
      {!busy && !visible.length && <p>{tr('Нет GIF')}</p>}
    </div>
    {error && <p role="status">{tr('Не удалось прочитать или сохранить GIF. Проверьте формат и размер.')}</p>}
    <footer className={styles.footer}>
      <button type="button" disabled={unavailable} onClick={() => inputRef.current?.click()}>{tr('Добавить GIF (до 5 МБ)')}</button>
      {rows.length > 0 && <button type="button" disabled={unavailable} onClick={() => {
        if (confirm(tr('Очистить сохранённые GIF на этом устройстве?'))) mutate(() => clearLocalGifs(accountId));
      }}>{tr('Очистить')}</button>}
      <input ref={inputRef} type="file" accept="image/gif,.gif" hidden onChange={event => {
        const file = event.target.files?.[0];
        event.target.value = '';
        if (file) mutate(() => importLocalGif(accountId, file));
      }} />
    </footer>
  </section>;
}
