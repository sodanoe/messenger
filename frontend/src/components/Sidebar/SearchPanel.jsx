import { useEffect, useRef, useState } from 'react';
import { tr, useLanguage } from '../../i18n';
import { createGroup } from '../../services/groups';
import { setUserBlocked } from '../../services/contacts';
import useAppStore from '../../store/useAppStore';
import MessageSearch from '../MessageSearch';
import PeopleDirectory, { PersonRow } from './PeopleDirectory';
import { Avatar } from '../PrivateImage';
import { initials } from '../../utils/format';
import { getAvatarColor } from '../../utils/avatarColor';
import { ChevronLeft, ChevronRight } from './SidebarIcons';
import toast from 'react-hot-toast';
import styles from './Sidebar.module.css';

function DirectoryProfile({ user, onBack, onWrite, onBlock, busy }) {
  return <section className={styles.directoryProfile} aria-label={tr('Профиль пользователя')}>
    <button type="button" className={styles.subHeader} onClick={onBack}>
      <ChevronLeft /> {tr('Назад к людям')}
    </button>
    <div className={styles.profileCard}>
      <div className={styles.profileAvatar} style={{ background: getAvatarColor(user.username) }}>
        <Avatar path={user.avatar_url}>{initials(user.username)}</Avatar>
      </div>
      <strong>{user.username}{user.is_bot && ' · '+tr('Бот')}</strong>
      <span className={styles.contactUsername}>@{user.username}</span>
    </div>
    <button type="button" className={styles.saveBtn} onClick={onWrite} disabled={busy}>{tr('Написать')}</button>
    <button type="button" className={styles.directoryBlock} onClick={onBlock} disabled={busy}>{tr('Заблокировать')}</button>
  </section>;
}

function PeopleResults({ query, onClose, onOpenChat }) {
  const chats = useAppStore(s => s.chats);
  const [selection, setSelection] = useState(null);
  const [busy, setBusy] = useState(false);
  const action = useRef(null);
  const term = query.trim();
  useEffect(() => () => { action.current?.abort(); action.current = null; }, []);

  const chosen = selection?.term === term ? selection.user : null;
  const direct = chats.filter(chat => chat.type === 'direct').map(chat => ({
    id: chat.other_user_id, chatId: chat.id, username: chat.name || tr('Удалённый пользователь'),
    avatar_url: chat.avatar_url, is_bot: chat.peer_is_bot, is_online: chat.is_online, hidden: chat.hidden,
  }));
  const directByUser = new Map(direct.filter(user => user.id != null).map(user => [user.id, user]));
  const matches = term ? direct.filter(user => user.username.toLowerCase().includes(term.toLowerCase())) : [];

  function openExisting(user) {
    const state = useAppStore.getState();
    const chat = state.chats.find(item => item.id === user.chatId);
    if (!chat) return toast.error(tr('Чат не найден'));
    if (chat.hidden) return mutate(async () => ({ id: chat.id }));
    state.setCurrentChat(chat);
    onClose();
  }

  async function mutate(create) {
    if (action.current) return;
    const controller = new AbortController(); action.current = controller; setBusy(true);
    try {
      const result = await create(controller.signal);
      if (!controller.signal.aborted && result?.id) await onOpenChat(result.id, controller.signal);
    } catch (error) {
      if (!controller.signal.aborted) toast.error(error.message);
    } finally {
      if (action.current === controller) { action.current = null; setBusy(false); }
    }
  }

  function start(user) {
    const existing = directByUser.get(user.id);
    if (existing) return openExisting(existing);
    // A negative local ID identifies a recipient draft, never an API chat.
    useAppStore.getState().setCurrentChat({
      id: -user.id, draft: true, type: 'direct', other_user_id: user.id,
      name: user.username, avatar_url: user.avatar_url, peer_is_bot:user.is_bot, contact_status: null,
    });
    onClose();
  }

  function block(user) {
    if (!confirm(tr('Заблокировать {}?', user.username))) return;
    return mutate(async signal => {
      await setUserBlocked(user.id, true);
      if (!signal.aborted) {
        setSelection(null);
        toast.success(tr('{} заблокирован', user.username));
      }
      return null;
    });
  }

  function create() {
    const name = prompt(tr('Название группы:'));
    if (!name?.trim()) return;
    mutate(() => createGroup(name.trim()));
  }

  if (chosen) return <DirectoryProfile user={chosen} busy={busy}
    onBack={() => setSelection(null)} onWrite={() => start(chosen)} onBlock={() => block(chosen)} />;

  return <div className={styles.searchPanel}>
    <button type="button" className={styles.createGroupRow} disabled={busy} onClick={create}>
      <span className={styles.createGroupIcon} aria-hidden="true">👥</span>
      <span className={styles.createGroupLabel}>{tr('Создать закрытую группу')}</span>
      <span className={styles.createGroupChevron}><ChevronRight/></span>
    </button>
    {matches.length > 0 && <section aria-label={tr('Личные диалоги')}>
      <div className={styles.sectionLabel}>{tr('Личные диалоги')}</div>
      {matches.map(user => <PersonRow key={user.chatId} user={user} existing disabled={busy} onClick={() => openExisting(user)}/>)}
    </section>}
    <PeopleDirectory key={term} query={term} directByUser={directByUser} disabled={busy}
      onSelect={user => setSelection({ term, user })} onOpenExisting={openExisting}/>
  </div>;
}

export default function SearchPanel({ onClose, onOpenChat }) {
  useLanguage();
  const [query, setQuery] = useState('');
  const [mode, setMode] = useState('people');
  function selectMode(next) {
    setMode(next);
    setQuery(value => Array.from(value).slice(0, next === 'people' ? 64 : 128).join(''));
  }
  return <aside className={`${styles.sidebar} sidebar`}>
    <div className={styles.header}>
      <input className={styles.searchHeaderInput}
        aria-label={tr(mode === 'people' ? 'Поиск сотрудников...' : 'Поиск по сообщениям...')}
        placeholder={tr(mode === 'people' ? 'Поиск сотрудников...' : 'Поиск по сообщениям...')}
        maxLength={mode === 'people' ? 64 : 128} value={query} onChange={event => setQuery(event.target.value)} autoFocus/>
      <button type="button" className={styles.closeBtnMobile} onClick={onClose} title={tr('Закрыть')}>✕</button>
    </div>
    <div className={styles.searchTabs} role="group" aria-label={tr('Поиск')}>
      <button type="button" aria-pressed={mode === 'people'} onClick={() => selectMode('people')}>{tr('Люди')}</button>
      <button type="button" aria-pressed={mode === 'messages'} onClick={() => selectMode('messages')}>{tr('Сообщения')}</button>
    </div>
    {mode === 'people' ? <PeopleResults query={query} onClose={onClose} onOpenChat={onOpenChat}/> :
      <MessageSearch query={query} onOpen={(item, signal) => onOpenChat(item.chat_id, signal, item)}/>}
  </aside>;
}
