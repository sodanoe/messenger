import { tr, useLanguage } from '../../i18n';
import { useCallback, useEffect, useState } from 'react';
import useAppStore from '../../store/useAppStore';
import { api } from '../../services/api';
import { useBuildUpdate } from '../../hooks/useBuildUpdate';
import { draftStorage } from '../../utils/draftStorage';
import { migrateLegacyNotifications } from '../../services/notificationPreferences';
import { freshPageUrl, hasActiveComposerWork, hasUnsavedComposerWork } from '../../utils/buildUpdate';
import { setDirectChatHidden } from '../../services/chats';
import { locateMessage } from '../../services/messages';
import { parseMessagePermalink } from '../../utils/messagePermalink';
import { Avatar } from '../PrivateImage';
import ChatList from './ChatList/ChatList';
import ChannelDirectory from './ChannelDirectory/ChannelDirectory';
import MentionInbox from './MentionInbox/MentionInbox';
import ThreadInbox from './ThreadInbox';
import SavedInbox from './SavedInbox';
import SearchPanel from './SearchPanel';
import ProfilePanel from './ProfilePanel';
import { ChevronRight } from './SidebarIcons';
import { initials } from '../../utils/format';
import { getAvatarColor } from '../../utils/avatarColor';
import toast from 'react-hot-toast';
import styles from './Sidebar.module.css';

function SearchIcon() {
  return (
    <svg width="18" height="18" viewBox="0 0 24 24" fill="none" stroke="currentColor" strokeWidth="2" strokeLinecap="round" strokeLinejoin="round">
      <circle cx="11" cy="11" r="8" />
      <line x1="21" y1="21" x2="16.65" y2="16.65" />
    </svg>
  );
}

export default function Sidebar() {
  useLanguage();
  const availableBuild = useBuildUpdate();
  const me = useAppStore(s => s.me);
  const chats = useAppStore(s => s.chats);
  const { setChats, setCurrentChat } = useAppStore.getState();

  const [screen, setScreen] = useState('chats');
  const [filter, setFilter] = useState('all');
  const [theme, setTheme] = useState(
    () => localStorage.getItem('theme') || 'system',
  );

  useEffect(() => { migrateLegacyNotifications(me,chats); }, [me,chats]);

  useEffect(() => {
    const { onlineIds } = useAppStore.getState();
    let active = true;
    api('/chats/', 'GET')
      .then(data => { if (active) setChats(data?.chats || [], onlineIds); })
      .catch(() => { if (active) toast.error(tr("Не удалось загрузить список чатов")); });
    return () => { active = false; };
  }, [setChats]);

  useEffect(() => {
    function onKey(e) {
      if (e.key === 'Escape' && screen !== 'chats') setScreen('chats');
    }
    document.addEventListener('keydown', onKey);
    return () => document.removeEventListener('keydown', onKey);
  }, [screen]);

  useEffect(() => {
    if (theme === 'system') {
      document.documentElement.removeAttribute('data-theme');
      localStorage.removeItem('theme');
    } else {
      document.documentElement.setAttribute('data-theme', theme);
      localStorage.setItem('theme', theme);
    }
  }, [theme]);

  const openChatFromDirectory = useCallback(async (id, signal, messageTarget = null, expectedChatVersion = null) => {
    const { onlineIds, sessionVersion } = useAppStore.getState();
    const stale = () => signal.aborted || useAppStore.getState().sessionVersion !== sessionVersion ||
      (expectedChatVersion != null && useAppStore.getState().chatVersion !== expectedChatVersion);
    const data = await api('/chats/', 'GET', null, true, signal);
    if (stale()) return;
    setChats(data?.chats || [], onlineIds);
    let chat = useAppStore.getState().chats.find(item => item.id === id);
    if (!chat) throw new Error(tr("Чат недоступен. Обновите список."));
    if (chat.type === 'direct' && chat.hidden) {
      await setDirectChatHidden(id, false);
      if (stale()) return;
      chat = useAppStore.getState().chats.find(item => item.id === id);
      if (!chat) throw new Error(tr("Чат недоступен. Обновите список."));
    }
    setFilter('all');
    setCurrentChat(chat);
    if (messageTarget) useAppStore.getState().requestMessageJump(id, messageTarget.message_id, messageTarget.thread_root_id);
    setScreen('chats');
  }, [setChats, setCurrentChat]);

  useEffect(() => {
    if (!me?.id) return;
    let active;
    const consume = hash => {
      if (window.location.hash === hash) {
        history.replaceState(history.state, '', window.location.pathname + window.location.search);
      }
    };
    async function openLink() {
      active?.abort();
      const hash = window.location.hash;
      if (!hash.startsWith('#message/')) return;
      const link = parseMessagePermalink(hash);
      if (!link) { toast.error(tr("Сообщение недоступно")); consume(hash); return; }
      const controller = new AbortController();
      active = controller;
      const {sessionVersion, chatVersion} = useAppStore.getState();
      const obsolete = () => controller.signal.aborted || window.location.hash !== hash ||
        useAppStore.getState().sessionVersion !== sessionVersion;
      try {
        const location = await locateMessage(link.chatId, link.messageId, controller.signal);
        if (obsolete()) return;
        // A later manual chat selection wins over a slow link resolution.
        if (useAppStore.getState().chatVersion !== chatVersion) { consume(hash); return; }
        await openChatFromDirectory(link.chatId, controller.signal, location, chatVersion);
        if (!obsolete()) consume(hash);
      } catch (error) {
        if (obsolete()) return;
        if ([403, 404, 422].includes(error.status)) {
          toast.error(tr("Сообщение недоступно"));
          consume(hash);
        } else {
          toast.error(tr("Не удалось открыть ссылку. Обновите страницу для повторной попытки."));
        }
      }
    }
    openLink();
    window.addEventListener('hashchange', openLink);
    return () => {active?.abort(); window.removeEventListener('hashchange', openLink);};
  }, [me?.id, openChatFromDirectory]);


  function updateApplication() {
    if (!availableBuild) return;
    const state = useAppStore.getState();
    if (hasActiveComposerWork(state)) {
      toast(tr("Дождитесь завершения отправки или загрузки"));
      return;
    }
    if (hasUnsavedComposerWork(state,draftStorage.flush()) && !window.confirm(tr("Несохранённый текст, вложения или неотправленные сообщения могут потеряться при обновлении. Продолжить?"))) return;
    window.location.replace(freshPageUrl(window.location.href, availableBuild));
  }

  // ─── Хедер ───────────────────────────────────────────────
  function renderHeader() {
    return (
      <div className={styles.header}>
        <span className={styles.title}>{tr(['profile', 'editProfile', 'settings', 'privacy', 'about', 'admin', 'sessions'].includes(screen) ? "Профиль" : "Чаты")}</span>
        <button
          className={`${styles.searchBtn} ${screen === 'search' ? styles.active : ''}`}
          onClick={() => setScreen('search')}
          title={tr("Поиск")}
        >
          <SearchIcon />
        </button>
        <button
          className={`${styles.myAvatarBtn} ${['profile', 'editProfile', 'settings', 'privacy', 'about', 'admin', 'sessions'].includes(screen) ? styles.active : ''}`}
          onClick={() => setScreen(['chats', 'search'].includes(screen) ? 'profile' : 'chats')}
          title={tr("Профиль")}
        >
          <div className={styles.myAvatar} style={!me?.avatar_url ? { background: getAvatarColor(me?.username) } : {}}>
            <Avatar path={me?.avatar_url}>{initials(me?.username || '?')}</Avatar>
          </div>
        </button>
      </div>
    );
  }

  // ─── Экраны ──────────────────────────────────────────────
  if (screen === 'chats') {
    return (
      <aside className={`${styles.sidebar} sidebar`}>
        {renderHeader()}
        <button type="button" className={styles.channelEntry} onClick={() => setScreen('channels')}>
          <span aria-hidden="true">#</span> {tr("Каналы")} <ChevronRight />
        </button>
        <button type="button" className={styles.channelEntry} onClick={() => setScreen('mentions')}>
          <span aria-hidden="true">@</span> {tr("Упоминания")} <ChevronRight />
        </button>
        <button type="button" className={styles.channelEntry} onClick={() => setScreen('threads')}>
          <span aria-hidden="true">☰</span> {tr("Мои треды")} <ChevronRight />
        </button>
        <button type="button" className={styles.channelEntry} onClick={() => setScreen('saved')}>
          <span aria-hidden="true">☆</span> {tr("Сохранённые сообщения")} <ChevronRight />
        </button>
        <div className={styles.filters}>
          <label htmlFor="chat-list-filter">{tr("Показать")}</label>
          <select id="chat-list-filter" value={filter} onChange={event => setFilter(event.target.value)} aria-label={tr("Фильтр чатов")}>
            {[
              ['all', 'Все чаты'], ['unread', 'Непрочитанные'], ['direct', 'Личные диалоги'],
              ['channel', 'Каналы'], ['group', 'Группы'], ['archive', 'Архив'],
            ].map(([value,label]) => <option key={value} value={value}>{tr(label)}</option>)}
          </select>
        </div>
        <div className={styles.chatListContainer}>
          <ChatList chats={chats || []} filter={filter} />
        </div>
        {availableBuild && <button type="button" className={styles.updateNotice}
          aria-label={tr("Обновить приложение")} onClick={updateApplication}>
          <span aria-hidden="true">↻</span>
          <strong>{tr("Доступно обновление")}</strong><small>v{availableBuild.version}</small>
        </button>}
      </aside>
    );
  }

  if (screen === 'threads') {
    return <aside className={styles.sidebar + ' sidebar'}><ThreadInbox onClose={() => setScreen('chats')} onOpen={(item, signal) =>
      openChatFromDirectory(item.chat_id, signal, {message_id: item.last_message_id, thread_root_id: item.root_id})} /></aside>;
  }

  if (screen === 'saved') {
    return <aside className={styles.sidebar + ' sidebar'}><SavedInbox onClose={() => setScreen('chats')} onOpen={(item, signal) => openChatFromDirectory(item.chat_id, signal, item)} /></aside>;
  }

  if (screen === 'mentions') {
    return <aside className={`${styles.sidebar} sidebar`}><MentionInbox onClose={() => setScreen('chats')} onOpen={(item, signal) => openChatFromDirectory(item.chat_id, signal, item)} /></aside>;
  }

  if (screen === 'channels') {
    return <aside className={`${styles.sidebar} sidebar`}><ChannelDirectory onClose={() => setScreen('chats')} onOpen={openChatFromDirectory} /></aside>;
  }

  if (screen === 'search') {
    return <SearchPanel onClose={() => setScreen('chats')} onOpenChat={openChatFromDirectory} />;
  }

  return <ProfilePanel screen={screen} setScreen={setScreen} theme={theme} setTheme={setTheme} header={renderHeader()} />;
}
