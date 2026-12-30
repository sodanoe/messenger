import { useCallback, useEffect, useRef, useState } from 'react';
import { tr, useLanguage } from '../../../i18n';
import { createChannel, joinChannel, listChannels, validChannelSlug } from '../../../services/channels';
import toast from 'react-hot-toast';
import styles from './ChannelDirectory.module.css';

const initialForm = { name: '', slug: '', visibility: 'public', posting_policy: 'open', description: '' };

export default function ChannelDirectory({ onClose, onOpen, initialCreate = false }) {
  useLanguage();
  const [query, setQuery] = useState('');
  const term = query.trim();
  const [page, setPage] = useState(null);
  const [pending, setPending] = useState(true);
  const [failure, setFailure] = useState(null);
  const current = page?.term === term ? page : null;
  const channels = current?.channels || [];
  const cursor = current?.cursor ?? null;
  const error = failure?.term === term ? failure.message : '';
  const loading = pending || (!current && !error);
  const [form, setForm] = useState(() => initialCreate ? initialForm : null);
  const [busy, setBusy] = useState(false);
  const request = useRef(null);
  const action = useRef(null);

  const load = useCallback(async (next = null) => {
    request.current?.abort();
    const controller = new AbortController();
    request.current = controller;
    setPending(true);
    setFailure(null);
    try {
      const result = await listChannels(next, controller.signal, term);
      if (request.current !== controller || controller.signal.aborted) return;
      setPage(previous => {
        const merged = new Map((next == null || previous?.term !== term ? [] : previous.channels).map(channel => [channel.id, channel]));
        for (const channel of result.channels) merged.set(channel.id, channel);
        return { term, channels: [...merged.values()], cursor: result.next_cursor ?? null };
      });
    } catch (e) {
      if (!controller.signal.aborted && request.current === controller) setFailure({term, message:e.message, cursor:next});
    } finally {
      if (request.current === controller) setPending(false);
    }
  }, [term]);

  useEffect(() => {
    const timer = setTimeout(() => load(), term ? 250 : 0);
    return () => {
      clearTimeout(timer);
      request.current?.abort();
      request.current = null;
    };
  }, [load, term]);

  useEffect(() => () => {
    action.current?.abort();
    action.current = null;
  }, []);

  async function open(id, join = false, channelForm = null) {
    if (action.current) return;
    const controller = new AbortController();
    action.current = controller;
    setBusy(true);
    try {
      // Do not cancel a mutation after sending it. If the screen has closed,
      // the next list refresh still discovers the committed membership.
      const channel = channelForm ? await createChannel(channelForm)
        : join ? await joinChannel(id) : { id };
      if (controller.signal.aborted) return;
      if (channelForm || join) {
        setForm(null);
        setPage(previous => previous?.term === term && (!channelForm || !term)
          ? { ...previous, channels: [channel, ...previous.channels.filter(item => item.id !== channel.id)] }
          : previous);
      }
      await onOpen(channel.id, controller.signal);
    } catch (e) {
      if (!controller.signal.aborted) toast.error(e.message);
    } finally {
      if (action.current === controller) {
        action.current = null;
        setBusy(false);
      }
    }
  }

  function submit(e) {
    e.preventDefault();
    if (!form.name.trim() || !validChannelSlug(form.slug.trim())) {
      toast.error(tr('Укажите название и корректный адрес канала'));
      return;
    }
    open(null, false, form);
  }

  return (
    <section className={styles.directory} aria-label={tr('Каналы')}>
      <header className={styles.header}>
        <button type="button" className={styles.back} onClick={onClose} aria-label={tr('Назад к чатам')}>‹</button>
        <h2>{tr('Каналы')}</h2>
        <button type="button" className={styles.refresh} onClick={() => load()} disabled={loading || busy} title={tr('Обновить список каналов')}>↻</button>
      </header>
      <p className={styles.directoryHint}>{tr("Каналы имеют адрес и каталог. Обычные группы остаются закрытыми и видны в списке чатов.")}</p>
      {!form && <input className={styles.searchInput} type="search" maxLength={128}
        placeholder={tr('Поиск каналов...')} aria-label={tr('Поиск каналов...')}
        value={query} disabled={busy} onChange={event => setQuery(event.target.value)} />}
      {!form ? (
        <button type="button" className={styles.create} onClick={() => setForm(initialForm)} disabled={busy}>
          <span aria-hidden="true">＋</span> {tr('Создать канал')}
        </button>
      ) : (
        <form className={styles.form} onSubmit={submit}>
          <label>{tr('Название канала')}
            <input autoFocus required maxLength={128} value={form.name} onChange={e => setForm({ ...form, name: e.target.value })} />
          </label>
          <label>{tr('Адрес канала (#slug)')}
            <input required minLength={3} maxLength={64} placeholder="engineering" autoCapitalize="none" autoCorrect="off" value={form.slug} onChange={e => setForm({ ...form, slug: e.target.value })} />
          </label>
          <div className={styles.hint}>{tr('Латинские строчные буквы, цифры и дефисы (3–64 символа)')}</div>
          <label>{tr('Видимость')}
            <select aria-label={tr("Видимость")} value={form.visibility} onChange={e => setForm({ ...form, visibility: e.target.value })}>
              <option value="public">{tr('Публичный канал')}</option>
              <option value="private">{tr('Приватный канал')}</option>
            </select>
          </label>
          <p className={styles.hint}>{form.visibility === 'public' ? tr('Любой пользователь организации может вступить.') : tr('Видят только приглашённые участники.')}</p>
          <label>{tr('Публикации')}
            <select value={form.posting_policy} onChange={e => setForm({ ...form, posting_policy: e.target.value })}>
              <option value="open">{tr('Все участники')}</option>
              <option value="news">{tr('Только владелец и авторы')}</option>
            </select>
          </label>
          {form.posting_policy === 'news' && <p className={styles.hint}>{tr('Все участники могут отвечать в ветках и ставить реакции.')}</p>}
          <label>{tr('Описание (необязательно)')}
            <textarea maxLength={512} rows={2} value={form.description} onChange={e => setForm({ ...form, description: e.target.value })} />
          </label>
          <div className={styles.actions}>
            <button type="button" onClick={() => setForm(null)} disabled={busy}>{tr('Отмена')}</button>
            <button type="submit" className={styles.primary} disabled={busy}>{tr('Создать канал')}</button>
          </div>
        </form>
      )}
      <div className={styles.list} aria-busy={loading}>
        {error && <div role="alert" className={styles.error}>{error}<button onClick={() => load(failure?.cursor ?? null)}>{tr('Повторить')}</button></div>}
        {!loading && !error && !channels.length && <div className={styles.empty}>{tr(term ? 'Каналы не найдены' : 'Каналов пока нет')}</div>}
        {channels.map(channel => (
          <article key={channel.id} className={styles.row}>
            <span className={styles.icon} aria-hidden="true">{channel.visibility === 'private' ? '🔒' : '#'}</span>
            <div className={styles.info}>
              <strong>{channel.name}</strong>
              <span className={styles.slug}>#{channel.slug} · {tr(channel.visibility === 'private' ? 'Приватный' : 'Публичный')}{channel.posting_policy === 'news' && ' · ' + tr('Новостной')}{channel.archived && ' · ' + tr('В архиве')}</span>
              {channel.description && <span className={styles.description}>{channel.description}</span>}
            </div>
            <button type="button" className={styles.rowAction} disabled={busy || (channel.archived && !channel.role)}
              aria-label={tr(channel.role ? 'Открыть #{}' : 'Вступить в #{}', channel.slug)}
              onClick={() => open(channel.id, !channel.role)}>
              {tr(channel.role ? 'Открыть' : 'Вступить')}
            </button>
          </article>
        ))}
        {loading && <div className={styles.empty}>{tr('Загрузка…')}</div>}
        {!loading && cursor != null && !error && <button className={styles.more} onClick={() => load(cursor)} disabled={busy}>{tr('Ещё каналы')}</button>}
      </div>
    </section>
  );
}
