import { tr, useLanguage, setLanguage } from '../../i18n';
import BuildVersion from '../BuildVersion';
import { useEffect, useRef, useState } from 'react';
import useAppStore from '../../store/useAppStore';
import { api, logoutSession, uploadAvatar } from '../../services/api';
import { ensureContact, searchUsers } from '../../services/contacts';
import { Avatar } from '../PrivateImage';
import ChatList from './ChatList/ChatList';
import ChannelDirectory from './ChannelDirectory/ChannelDirectory';
import MentionInbox from './MentionInbox/MentionInbox';
import MessageSearch from '../MessageSearch';
import { initials } from '../../utils/format';
import { getAvatarColor } from '../../utils/avatarColor';
import { createGroup } from '../../services/groups';
import toast from 'react-hot-toast';
import styles from './Sidebar.module.css';

function ChevronRight() {
  return (
    <svg width="14" height="14" viewBox="0 0 24 24" fill="none" stroke="currentColor" strokeWidth="2" strokeLinecap="round" strokeLinejoin="round">
      <polyline points="9 18 15 12 9 6" />
    </svg>
  );
}

function ChevronLeft() {
  return (
    <svg width="16" height="16" viewBox="0 0 24 24" fill="none" stroke="currentColor" strokeWidth="2" strokeLinecap="round" strokeLinejoin="round">
      <polyline points="15 18 9 12 15 6" />
    </svg>
  );
}

function SearchIcon() {
  return (
    <svg width="18" height="18" viewBox="0 0 24 24" fill="none" stroke="currentColor" strokeWidth="2" strokeLinecap="round" strokeLinejoin="round">
      <circle cx="11" cy="11" r="8" />
      <line x1="21" y1="21" x2="16.65" y2="16.65" />
    </svg>
  );
}

// ─── Индикатор статуса дружбы ─────────────────────────────
function FriendshipBadge({ status, isMutual }) {
  if (status === 'accepted' && isMutual) {
    return <span className={styles.badgeFriends} title={tr("Друзья")}>{tr("✓ Друзья")}</span>;
  }
  if (status === 'pending') {
    return <span className={styles.badgePending} title={tr("Ожидает подтверждения")}>{tr("⏳ Ожидает")}</span>;
  }
  return null;
}

export default function Sidebar() {
  const language = useLanguage();
  const me = useAppStore(s => s.me);
  const isAdmin = useAppStore(s => s.isAdmin);
  const chats = useAppStore(s => s.chats);
  const lastInvite = useAppStore(s => s.lastInvite);
  const { setChats, setMe, setCurrentChat, setLastInvite } = useAppStore.getState();

  const fileInputRef = useRef(null);
  const pendingSearch = useRef(0);

  const [screen, setScreen] = useState('chats');
  const [searchQuery, setSearchQuery] = useState('');
  const [searchMode, setSearchMode] = useState('people');
  const [contacts, setContacts] = useState([]); // контакты с API (со статусом)
  const [searchResults, setSearchResults] = useState([]); // результаты поиска других юзеров
  const [searchLoading, setSearchLoading] = useState(false);
  const [notifications, setNotifications] = useState(true);
  useEffect(() => {
    setNotifications(localStorage.getItem('notifications:' + me?.id) !== 'off');
  }, [me?.id]);
  const [theme, setTheme] = useState(
    () => localStorage.getItem('theme') || 'system',
  );

  const [editName, setEditName] = useState('');
  const [editStatus, setEditStatus] = useState('');
  const [oldPass, setOldPass] = useState('');
  const [newPass, setNewPass] = useState('');
  const [confirmPass, setConfirmPass] = useState('');
  const [showOld, setShowOld] = useState(false);
  const [showNew, setShowNew] = useState(false);
  const [showConfirm, setShowConfirm] = useState(false);

  // ─── Загружаем контакты с API при открытии поиска ────────
  useEffect(() => {
    if (screen === 'search' && searchMode === 'people') {
      api('/contacts', 'GET')
        .then((data) => setContacts(Array.isArray(data) ? data : []))
        .catch(() => setContacts([]));
    }
  }, [screen, searchMode]);

  // ─── Поиск с дебаунсом ───────────────────────────────────
  useEffect(() => {
    if (screen !== 'search' || searchMode !== 'people' || !searchQuery.trim()) {
      setSearchResults([]);
      setSearchLoading(false);
      return;
    }
    let active = true;
    const t = setTimeout(async () => {
      setSearchLoading(true);
      try {
        const data = await searchUsers(searchQuery.trim());
        if (active) setSearchResults(Array.isArray(data) ? data : []);
      } catch (error) {
        if (active) {
          setSearchResults([]);
          toast.error(error.message || tr("Ошибка поиска"));
        }
      } finally {
        if (active) setSearchLoading(false);
      }
    }, 350);
    return () => { active = false; clearTimeout(t); };
  }, [searchQuery, screen, searchMode]);

  // ─── Контакты из chats стора (онлайн-статус актуальный) ──
  const directContacts = (chats || [])
    .filter((c) => c.type === 'direct')
    .map((c) => ({
      id: c.other_user_id,
      username: c.name || c.other_username || '?',
      is_online: c.is_online ?? false,
      avatar_url: c.avatar_url,
      chat: c,
    }));

  // ─── Объединяем контакты: статус из API + онлайн из стора ─
  const contactsById = Object.fromEntries(contacts.map((c) => [c.contact_user_id, c]));

  // Контакты с известным чатом — фильтруем по строке поиска
  const myContacts = directContacts
    .filter((c) =>
      !searchQuery ||
      c.username.toLowerCase().includes(searchQuery.toLowerCase()),
    )
    .map((c) => ({
      ...c,
      contactStatus: contactsById[c.id]?.status || null,
      // mutual = у обоих accepted (упрощённо: если мой статус accepted)
      isMutual: contactsById[c.id]?.status === 'accepted',
    }));

  // Результаты поиска по всем юзерам — исключаем тех кто уже в контактах
  const contactUserIds = new Set(directContacts.map((c) => c.id));
  const otherUsers = searchResults.filter((u) => !contactUserIds.has(u.id));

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
      if (e.key === 'Escape') {
        if (screen === 'search') {
          setScreen('chats');
          setSearchQuery('');
        } else if (screen !== 'chats') setScreen('chats');
      }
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

  function openEditProfile() {
    setEditName(me?.username || '');
    setEditStatus(me?.status || '');
    setScreen('editProfile');
  }

  // ─── Открыть диалог с контактом ──────────────────────────
  function openContactChat(contact) {
    const chat = chats.find((c) => c.other_user_id === contact.id);
    if (chat) {
      setCurrentChat(chat);
      setScreen('chats');
      setSearchQuery('');
    } else {
      toast.error(tr("Чат не найден"));
    }
  }

  // ─── Начать диалог с новым пользователем ─────────────────
  async function startChatWithUser(user) {
    const attempt = ++pendingSearch.current;
    const version = useAppStore.getState().chatVersion;
    try {
      await ensureContact(user.username);
      await api('/chats/direct', 'POST', { user_id: user.id });
      const data = await api('/chats/', 'GET');
      if (data?.chats) setChats(data.chats);
      const newChat = (data?.chats || []).find((c) => c.other_user_id === user.id);
      if (newChat && attempt === pendingSearch.current && version === useAppStore.getState().chatVersion) {
        setCurrentChat(newChat);
        setScreen('chats');
        setSearchQuery('');
      }
    } catch (e) {
      toast.error(e.message);
    }
  }

  async function handleAvatarChange(e) {
    const file = e.target.files?.[0];
    if (!file) return;
    e.target.value = '';
    try {
      const data = await uploadAvatar(file);
      setMe({ ...me, avatar_url: data.url, avatar_id: data.id });
      toast.success(tr("Аватар обновлён"));
    } catch (err) {
      toast.error(err.message);
    }
  }

  async function deleteAvatar() {
    if (!me?.avatar_id || !confirm(tr("Удалить текущее фото профиля?"))) return;
    try {
      await api('/users/me/avatar/' + me.avatar_id, 'DELETE');
      setMe(await api('/users/me'));
    } catch (error) {
      toast.error(error.message);
    }
  }

  async function saveProfile() {
    try {
      setMe(await api('/users/me', 'PATCH', { username: editName.trim(), status: editStatus }));
      toast.success(tr("Сохранено"));
      setScreen('profile');
    } catch (e) {
      toast.error(e.message);
    }
  }

  async function savePassword() {
    if (!oldPass || newPass.length < 6 || new TextEncoder().encode(newPass).length > 72) {
      toast.error(tr("Укажите старый пароль и новый от 6 символов до 72 байт"));
      return;
    }
    if (newPass !== confirmPass) {
      toast.error(tr("Пароли не совпадают"));
      return;
    }
    try {
      await api('/auth/change-password', 'POST', {
        old_password: oldPass,
        new_password: newPass,
      });
      toast.success(tr("Пароль изменён. Войдите заново"));
      useAppStore.getState().logout();
      setOldPass(''); setNewPass(''); setConfirmPass('');
      setScreen('profile');
    } catch (e) {
      toast.error(e.message);
    }
  }

  async function openChatFromDirectory(id, signal, messageTarget = null) {
    const { onlineIds } = useAppStore.getState();
    const data = await api('/chats/', 'GET', null, true, signal);
    if (signal.aborted) return;
    setChats(data?.chats || [], onlineIds);
    const chat = useAppStore.getState().chats.find(item => item.id === id);
    if (!chat) throw new Error(tr("Канал недоступен. Обновите список."));
    setCurrentChat(chat);
    if (messageTarget) useAppStore.getState().requestMessageJump(id, messageTarget.message_id, messageTarget.thread_root_id);
    setScreen('chats');
  }

  async function handleCreateGroup() {
    const name = prompt(tr("Название группы:"));
    if (!name?.trim()) return;
    try {
      await createGroup(name.trim());
      const data = await api('/chats/', 'GET');
      if (data?.chats) setChats(data.chats);
      toast.success(tr("Группа создана"));
    } catch (e) {
      toast.error(e.message);
    }
  }

  async function genInvite() {
    try {
      const r = await api('/auth/invite', 'POST');
      setLastInvite(r.code);
      toast.success(tr("Инвайт создан"));
    } catch (error) { toast.error(error.message); }
  }

  function copyInvite() {
    if (!lastInvite) return;
    navigator.clipboard.writeText(lastInvite).catch(() => prompt(tr("Скопируй код:"), lastInvite));
    toast.success(tr("Скопировано"));
  }

  function renderAvatarInput() {
    return (
      <input ref={fileInputRef} type="file" accept="image/*" style={{ display: 'none' }} onChange={handleAvatarChange} />
    );
  }

  function renderProfileAvatar(withEdit = false) {
    return (
      <div
        className={styles.profileAvatar}
        style={!me?.avatar_url ? { background: getAvatarColor(me?.username) } : {}}
        onClick={withEdit ? () => fileInputRef.current?.click() : undefined}
      >
        <Avatar path={me?.avatar_url}>{initials(me?.username || '?')}</Avatar>
        {withEdit && (
          <div className={styles.profileEditBadge} onClick={(e) => { e.stopPropagation(); fileInputRef.current?.click(); }}>✎</div>
        )}
        {renderAvatarInput()}
      </div>
    );
  }

  // ─── Хедер ───────────────────────────────────────────────
  function renderHeader() {
    if (screen === 'search') {
      return (
        <div className={styles.header}>
          <input
            className={styles.searchHeaderInput}
            placeholder={tr(searchMode === "people" ? "Поиск контактов и пользователей..." : "Поиск по сообщениям...")}
            maxLength={searchMode === "messages" ? 128 : 64}
            value={searchQuery}
            onChange={(e) => setSearchQuery(e.target.value)}
            autoFocus
          />
          <button
            className={styles.closeBtnMobile}
            onClick={() => { setScreen('chats'); setSearchQuery(''); }}
            title={tr("Закрыть")}
          >
            ✕
          </button>
        </div>
      );
    }

    return (
      <div className={styles.header}>
        <span className={styles.title}>{tr("Чаты")}</span>
        <button
          className={`${styles.searchBtn} ${screen === 'search' ? styles.active : ''}`}
          onClick={() => setScreen('search')}
          title={tr("Поиск")}
        >
          <SearchIcon />
        </button>
        <button
          className={`${styles.myAvatarBtn} ${['profile', 'editProfile', 'settings', 'privacy', 'favorites'].includes(screen) ? styles.active : ''}`}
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
        <div className={styles.chatListContainer}>
          <ChatList chats={chats || []} />
        </div>
      </aside>
    );
  }

  if (screen === 'mentions') {
    return <aside className={`${styles.sidebar} sidebar`}><MentionInbox onClose={() => setScreen('chats')} onOpen={(item, signal) => openChatFromDirectory(item.chat_id, signal, item)} /></aside>;
  }

  if (screen === 'channels') {
    return <aside className={`${styles.sidebar} sidebar`}><ChannelDirectory onClose={() => setScreen('chats')} onOpen={openChatFromDirectory} /></aside>;
  }

  if (screen === 'search') {
    return (
      <aside className={`${styles.sidebar} sidebar`}>
        {renderHeader()}
        <div className={styles.searchTabs} role="group" aria-label={tr('Поиск')}>
          <button type="button" aria-pressed={searchMode === 'people'} onClick={() => { setSearchMode('people'); setSearchQuery(q => q.slice(0,64)); }}>{tr('Контакты')}</button>
          <button type="button" aria-pressed={searchMode === 'messages'} onClick={() => { setSearchMode('messages'); setSearchQuery(q => q.slice(0,128)); }}>{tr('Сообщения')}</button>
        </div>
        {searchMode === 'messages' ? <MessageSearch query={searchQuery} onOpen={(item,signal) => openChatFromDirectory(item.chat_id,signal,item)} /> :
        <div className={styles.searchPanel}>
          <div className={styles.createGroupRow} onClick={handleCreateGroup}>
            <span className={styles.createGroupIcon}>
              <svg width="18" height="18" viewBox="0 0 24 24" fill="none" stroke="currentColor" strokeWidth="2" strokeLinecap="round" strokeLinejoin="round">
                <path d="M17 21v-2a4 4 0 0 0-4-4H5a4 4 0 0 0-4 4v2" />
                <circle cx="9" cy="7" r="4" />
                <path d="M23 21v-2a4 4 0 0 0-3-3.87" />
                <path d="M16 3.13a4 4 0 0 1 0 7.75" />
              </svg>
            </span>
            <span className={styles.createGroupLabel}>{tr("Создать закрытую группу")}</span>
            <span className={styles.createGroupChevron}><ChevronRight /></span>
          </div>

          {/* ─── Мои контакты ─── */}
          <div className={styles.sectionLabel}>{tr("Контакты")}</div>
          <div className={styles.contactsList}>
            {myContacts.length === 0 && !searchQuery && (
              <div style={{ padding: '20px 16px', color: 'var(--text2)', fontSize: 13, textAlign: 'center' }}>
                {tr("Нет контактов")}
              </div>
            )}
            {myContacts.length === 0 && searchQuery && otherUsers.length === 0 && !searchLoading && (
              <div style={{ padding: '20px 16px', color: 'var(--text2)', fontSize: 13, textAlign: 'center' }}>
                {tr("Ничего не найдено")}
              </div>
            )}
            {myContacts.map((c) => (
              <div key={c.id} className={styles.contactRow} onClick={() => openContactChat(c)}>
                <div className={styles.contactAvatar} style={{ background: getAvatarColor(c.username) }}>
                  <Avatar path={c.avatar_url}>{initials(c.username)}</Avatar>
                </div>
                <div style={{ flex: 1, minWidth: 0 }}>
                  <div className={styles.contactName}>{c.username}</div>
                  <div style={{ display: 'flex', alignItems: 'center', gap: 6, marginTop: 2 }}>
                    <span className={styles.contactUsername}>@{c.username}</span>
                    <FriendshipBadge status={c.contactStatus} isMutual={c.isMutual} />
                  </div>
                </div>
                <span className={c.is_online ? styles.contactStatusOn : styles.contactStatusOff}>
                  {c.is_online ? tr("в сети") : tr("не в сети")}
                </span>
              </div>
            ))}
          </div>

          {/* ─── Другие пользователи (только при поиске) ─── */}
          {searchQuery && otherUsers.length > 0 && (
            <>
              <div className={styles.sectionLabel}>{tr("Другие пользователи")}</div>
              <div className={styles.contactsList}>
                {otherUsers.map((u) => (
                  <div key={u.id} className={styles.contactRow} onClick={() => startChatWithUser(u)}>
                    <div className={styles.contactAvatar} style={{ background: getAvatarColor(u.username) }}>
                      <Avatar path={u.avatar_url}>{initials(u.username)}</Avatar>
                    </div>
                    <div style={{ flex: 1, minWidth: 0 }}>
                      <div className={styles.contactName}>{u.username}</div>
                      <div className={styles.contactUsername}>@{u.username}</div>
                    </div>
                    <span className={styles.startChatHint}>{tr("Написать")}</span>
                  </div>
                ))}
              </div>
            </>
          )}

          {searchLoading && (
            <div style={{ padding: '12px 16px', color: 'var(--text2)', fontSize: 13, textAlign: 'center' }}>
              {tr("Поиск...")}
            </div>
          )}
        </div>}
      </aside>
    );
  }

  if (screen === 'profile') {
    return (
      <aside className={`${styles.sidebar} sidebar`}>
        {renderHeader()}
        <div className={styles.panel}>
          <div className={styles.profileCard}>
            {renderProfileAvatar(true)}
            <button type="button" className={styles.photoAction} onClick={() => fileInputRef.current?.click()}>
              {me?.avatar_url ? tr("Сменить фото") : tr("Добавить фото")}
            </button>
            {me?.avatar_id && <button className={styles.photoAction} onClick={deleteAvatar}>{tr("Удалить фото")}</button>}
            <div className={styles.profileName}>{me?.username}</div>
            <div className={styles.profileUsername}>@{me?.username}</div>
            {me?.status && <div className={styles.profileUsername}>{me.status}</div>}
            <div className={styles.profileOnlineBadge}>{tr("В сети")}</div>
          </div>
          <BuildVersion />
          <div className={styles.profileMenu}>
            <div className={styles.profileSection}>
              <div className={styles.menuRow} onClick={openEditProfile}>
                <span className={styles.menuRowIcon}>
                  <svg width="18" height="18" viewBox="0 0 24 24" fill="none" stroke="currentColor" strokeWidth="2" strokeLinecap="round" strokeLinejoin="round">
                    <path d="M20 21v-2a4 4 0 0 0-4-4H8a4 4 0 0 0-4 4v2" /><circle cx="12" cy="7" r="4" />
                  </svg>
                </span>
                <div className={styles.menuRowBody}>
                  <div className={styles.menuRowLabel}>{tr("Редактировать профиль")}</div>
                  <div className={styles.menuRowSub}>{tr("Имя, статус")}</div>
                </div>
                <span className={styles.menuRowChevron}><ChevronRight /></span>
              </div>
              <div className={styles.menuRow} onClick={() => setScreen('settings')}>
                <span className={styles.menuRowIcon}>
                  <svg width="18" height="18" viewBox="0 0 24 24" fill="none" stroke="currentColor" strokeWidth="2" strokeLinecap="round" strokeLinejoin="round">
                    <circle cx="12" cy="12" r="3" />
                    <path d="M19.4 15a1.65 1.65 0 0 0 .33 1.82l.06.06a2 2 0 0 1-2.83 2.83l-.06-.06a1.65 1.65 0 0 0-1.82-.33 1.65 1.65 0 0 0-1 1.51V21a2 2 0 0 1-4 0v-.09A1.65 1.65 0 0 0 9 19.4a1.65 1.65 0 0 0-1.82.33l-.06.06a2 2 0 0 1-2.83-2.83l.06-.06A1.65 1.65 0 0 0 4.68 15a1.65 1.65 0 0 0-1.51-1H3a2 2 0 0 1 0-4h.09A1.65 1.65 0 0 0 4.6 9a1.65 1.65 0 0 0-.33-1.82l-.06-.06a2 2 0 0 1 2.83-2.83l.06.06A1.65 1.65 0 0 0 9 4.68a1.65 1.65 0 0 0 1-1.51V3a2 2 0 0 1 4 0v.09a1.65 1.65 0 0 0 1 1.51 1.65 1.65 0 0 0 1.82-.33l.06-.06a2 2 0 0 1 2.83 2.83l-.06.06A1.65 1.65 0 0 0 19.4 9a1.65 1.65 0 0 0 1.51 1H21a2 2 0 0 1 0 4h-.09a1.65 1.65 0 0 0-1.51 1z" />
                  </svg>
                </span>
                <div className={styles.menuRowBody}>
                  <div className={styles.menuRowLabel}>{tr("Настройки")}</div>
                  <div className={styles.menuRowSub}>{tr("Тема, уведомления, язык")}</div>
                </div>
                <span className={styles.menuRowChevron}><ChevronRight /></span>
              </div>
              <div className={styles.menuRow} onClick={() => setScreen('favorites')}>
                <span className={styles.menuRowIcon}>
                  <svg width="18" height="18" viewBox="0 0 24 24" fill="none" stroke="currentColor" strokeWidth="2" strokeLinecap="round" strokeLinejoin="round">
                    <path d="M19 21l-7-5-7 5V5a2 2 0 0 1 2-2h10a2 2 0 0 1 2 2z" />
                  </svg>
                </span>
                <div className={styles.menuRowBody}>
                  <div className={styles.menuRowLabel}>{tr("Избранное")}</div>
                  <div className={styles.menuRowSub}>{tr("Сохранённые сообщения")}</div>
                </div>
                <span className={styles.menuRowChevron}><ChevronRight /></span>
              </div>
              <div className={styles.menuRow} onClick={() => setScreen('privacy')}>
                <span className={styles.menuRowIcon}>
                  <svg width="18" height="18" viewBox="0 0 24 24" fill="none" stroke="currentColor" strokeWidth="2" strokeLinecap="round" strokeLinejoin="round">
                    <path d="M12 22s8-4 8-10V5l-8-3-8 3v7c0 6 8 10 8 10z" />
                  </svg>
                </span>
                <div className={styles.menuRowBody}>
                  <div className={styles.menuRowLabel}>{tr("Конфиденциальность")}</div>
                  <div className={styles.menuRowSub}>{tr("Сменить пароль")}</div>
                </div>
                <span className={styles.menuRowChevron}><ChevronRight /></span>
              </div>
            </div>
            {isAdmin && (
              <div className={styles.profileSection}>
                <div className={styles.menuRow}>
                  <span className={styles.menuRowIcon} style={{ color: '#F2D900' }}>
                    <svg width="18" height="18" viewBox="0 0 24 24" fill="none" stroke="currentColor" strokeWidth="2" strokeLinecap="round" strokeLinejoin="round">
                      <path d="M2 4l3 12h14l3-12-6 5-4-7-4 7-6-5zm3 16h14" />
                    </svg>
                  </span>
                  <div className={styles.menuRowBody}>
                    <div className={styles.menuRowLabel}>{tr("Админ-панель")}</div>
                    <div className={styles.menuRowSub}>{tr("Управление пользователями")}</div>
                  </div>
                  <span className={styles.menuRowChevron}><ChevronRight /></span>
                </div>
                <div className={styles.menuRow} onClick={genInvite}>
                  <span className={styles.menuRowIcon}>🔗</span>
                  <div className={styles.menuRowBody}><div className={styles.menuRowLabel}>{tr("Создать инвайт")}</div></div>
                </div>
                {lastInvite && (
                  <div className={styles.menuRow} onClick={copyInvite}>
                    <span className={styles.menuRowIcon}>📋</span>
                    <div className={styles.menuRowBody}><div className={styles.menuRowLabel}>{tr("Скопировать:")} {lastInvite}</div></div>
                  </div>
                )}
              </div>
            )}
            <div className={styles.profileSection}>
              <div className={`${styles.menuRow} ${styles.menuRowDanger}`} onClick={() => logoutSession().catch(() => toast.error(tr("Вы вышли на устройстве. Сервер не подтвердил выход.")))}>
                <span className={styles.menuRowIcon}>
                  <svg width="18" height="18" viewBox="0 0 24 24" fill="none" stroke="currentColor" strokeWidth="2" strokeLinecap="round" strokeLinejoin="round">
                    <path d="M9 21H5a2 2 0 0 1-2-2V5a2 2 0 0 1 2-2h4" />
                    <polyline points="16 17 21 12 16 7" />
                    <line x1="21" y1="12" x2="9" y2="12" />
                  </svg>
                </span>
                <div className={styles.menuRowBody}><div className={styles.menuRowLabel}>{tr("Выйти из аккаунта")}</div></div>
                <span className={styles.menuRowChevron}><ChevronRight /></span>
              </div>
            </div>
          </div>
        </div>
      </aside>
    );
  }

  if (screen === 'editProfile') {
    return (
      <aside className={`${styles.sidebar} sidebar`}>
        {renderHeader()}
        <div className={styles.panel}>
          <div className={styles.profileCard}>
            {renderProfileAvatar(true)}
            <button type="button" className={styles.photoAction} onClick={() => fileInputRef.current?.click()}>
              {me?.avatar_url ? tr("Сменить фото") : tr("Добавить фото")}
            </button>
            {me?.avatar_id && <button className={styles.photoAction} onClick={deleteAvatar}>{tr("Удалить фото")}</button>}
            <div className={styles.profileName}>{me?.username}</div>
            <div className={styles.profileUsername}>@{me?.username}</div>
            {me?.status && <div className={styles.profileUsername}>{me.status}</div>}
            <div className={styles.profileOnlineBadge}>{tr("В сети")}</div>
          </div>
          <div className={styles.subScreen}>
            <div className={styles.subHeader} onClick={() => setScreen('profile')}>
              <span className={styles.subHeaderBack}><ChevronLeft /></span>
              <span className={styles.subHeaderTitle}>{tr("Редактировать профиль")}</span>
            </div>
            <div className={styles.subContent}>
              <div className={styles.fieldGroup}>
                <label className={styles.fieldLabel}>{tr("Имя")}</label>
                <input className={styles.fieldInput} maxLength={64} disabled={isAdmin} value={editName} onChange={(e) => setEditName(e.target.value)} placeholder={tr("Введи имя")} />
                <span className={styles.fieldHint}>{tr("Видно собеседникам")}</span>
              </div>
              <div className={styles.fieldGroup}>
                <label className={styles.fieldLabel}>{tr("Статус")}</label>
                <input className={styles.fieldInput} maxLength={160} value={editStatus} onChange={(e) => setEditStatus(e.target.value)} placeholder={tr("Что делаешь?")} />
                <span className={styles.fieldHint}>{tr("Видно собеседникам")}</span>
              </div>
              <button className={styles.saveBtn} onClick={saveProfile}>{tr("Сохранить")}</button>
            </div>
          </div>
        </div>
      </aside>
    );
  }

  if (screen === 'settings') {
    const themes = [
      { id: 'system', label: tr("Системная"), color: '#888' },
      { id: 'dark', label: tr("Тёмная"), color: '#111' },
      { id: 'light', label: tr("Светлая"), color: '#fff' },
      { id: 'purple', label: tr("Пурпурная"), color: '#826FBB' },
    ];
    return (
      <aside className={`${styles.sidebar} sidebar`}>
        {renderHeader()}
        <div className={styles.panel}>
          <div className={styles.profileCard}>
            {renderProfileAvatar(false)}
            <div className={styles.profileName}>{me?.username}</div>
            <div className={styles.profileUsername}>@{me?.username}</div>
            {me?.status && <div className={styles.profileUsername}>{me.status}</div>}
            <div className={styles.profileOnlineBadge}>{tr("В сети")}</div>
          </div>
          <div className={styles.subScreen}>
            <div className={styles.subHeader} onClick={() => setScreen('profile')}>
              <span className={styles.subHeaderBack}><ChevronLeft /></span>
              <span className={styles.subHeaderTitle}>{tr("Настройки")}</span>
            </div>
            <div className={styles.subContent}>
              <div className={styles.fieldGroup}>
                <div className={styles.fieldLabel}>{tr("Тема")}</div>
                <div className={styles.themeRow}>
                  {themes.map((t) => (
                    <div key={t.id} className={styles.themeOption} onClick={() => setTheme(t.id)}>
                      <div className={`${styles.themeCircle} ${theme === t.id ? styles.selected : ''}`} style={{ background: t.color, border: t.id === 'light' ? '1px solid #D1DCE8' : undefined }}>
                        {theme === t.id && <div className={styles.themeCheck}>✓</div>}
                      </div>
                      <span className={`${styles.themeLabel} ${theme === t.id ? styles.selected : ''}`}>{t.label}</span>
                    </div>
                  ))}
                </div>
              </div>
              <div className={styles.fieldGroup}>
                <div className={styles.fieldLabel}>{tr("Уведомления")}</div>
                <div className={styles.settingRow}>
                  <span className={styles.settingIcon}>
                    <svg width="18" height="18" viewBox="0 0 24 24" fill="none" stroke="currentColor" strokeWidth="2" strokeLinecap="round" strokeLinejoin="round">
                      <path d="M18 8A6 6 0 0 0 6 8c0 7-3 9-3 9h18s-3-2-3-9" /><path d="M13.73 21a2 2 0 0 1-3.46 0" />
                    </svg>
                  </span>
                  <span className={styles.settingLabel}>{tr("Уведомления")}</span>
                  <button className={`${styles.toggle} ${notifications ? styles.on : styles.off}`} onClick={() => {
                    localStorage.setItem('notifications:' + me?.id, notifications ? 'off' : 'on');
                    setNotifications(!notifications);
                  }}>
                    <div className={styles.toggleKnob} />
                  </button>
                </div>
              </div>
              <div className={styles.fieldGroup}>
                <div className={styles.fieldLabel}>{tr("Язык")}</div>
                <div className={styles.menuRow} style={{ padding: '8px 0', borderRadius: 8 }}>
                  <span className={styles.settingIcon}>
                    <svg width="18" height="18" viewBox="0 0 24 24" fill="none" stroke="currentColor" strokeWidth="2" strokeLinecap="round" strokeLinejoin="round">
                      <circle cx="12" cy="12" r="10" /><line x1="2" y1="12" x2="22" y2="12" />
                      <path d="M12 2a15.3 15.3 0 0 1 4 10 15.3 15.3 0 0 1-4 10 15.3 15.3 0 0 1-4-10 15.3 15.3 0 0 1 4-10z" />
                    </svg>
                  </span>
                  <select className={styles.language} aria-label={tr("Язык")} value={language}
                    onChange={event => setLanguage(event.target.value)}>
                    <option value="ru" lang="ru">Русский</option>
                    <option value="en" lang="en">English</option>
                  </select>
                </div>
              </div>
            </div>
          </div>
        </div>
      </aside>
    );
  }

  if (screen === 'privacy') {
    return (
      <aside className={`${styles.sidebar} sidebar`}>
        {renderHeader()}
        <div className={styles.panel}>
          <div className={styles.profileCard}>
            {renderProfileAvatar(false)}
            <div className={styles.profileName}>{me?.username}</div>
            <div className={styles.profileUsername}>@{me?.username}</div>
            {me?.status && <div className={styles.profileUsername}>{me.status}</div>}
            <div className={styles.profileOnlineBadge}>{tr("В сети")}</div>
          </div>
          <div className={styles.subScreen}>
            <div className={styles.subHeader} onClick={() => setScreen('profile')}>
              <span className={styles.subHeaderBack}><ChevronLeft /></span>
              <span className={styles.subHeaderTitle}>{tr("Конфиденциальность")}</span>
            </div>
            <div className={styles.subContent}>
              <div className={styles.fieldGroup}>
                <label className={styles.fieldLabel}>{tr("Введите старый пароль")}</label>
                <div className={styles.passwordWrap}>
                  <input className={styles.fieldInput} type={showOld ? 'text' : 'password'} value={oldPass} onChange={(e) => setOldPass(e.target.value)} placeholder="••••••" />
                  <button className={styles.eyeBtn} onClick={() => setShowOld((v) => !v)}>{showOld ? '🙈' : '👁'}</button>
                </div>
              </div>
              <div className={styles.fieldGroup}>
                <label className={styles.fieldLabel}>{tr("Введите новый пароль")}</label>
                <div className={styles.passwordWrap}>
                  <input className={styles.fieldInput} type={showNew ? 'text' : 'password'} value={newPass} onChange={(e) => setNewPass(e.target.value)} placeholder="••••••" />
                  <button className={styles.eyeBtn} onClick={() => setShowNew((v) => !v)}>{showNew ? '🙈' : '👁'}</button>
                </div>
              </div>
              <div className={styles.fieldGroup}>
                <label className={styles.fieldLabel}>{tr("Повторите новый пароль")}</label>
                <div className={styles.passwordWrap}>
                  <input className={styles.fieldInput} type={showConfirm ? 'text' : 'password'} value={confirmPass} onChange={(e) => setConfirmPass(e.target.value)} placeholder="••••••" />
                  <button className={styles.eyeBtn} onClick={() => setShowConfirm((v) => !v)}>{showConfirm ? '🙈' : '👁'}</button>
                </div>
              </div>
              <p className={styles.fieldHint}>{tr("После смены пароля нужно войти заново на всех устройствах.")}</p>
              <button className={styles.saveBtn} onClick={savePassword}>{tr("Сохранить")}</button>
            </div>
          </div>
        </div>
      </aside>
    );
  }

  if (screen === 'favorites') {
    return (
      <aside className={`${styles.sidebar} sidebar`}>
        {renderHeader()}
        <div className={styles.panel}>
          <div className={styles.profileCard}>
            {renderProfileAvatar(false)}
            <div className={styles.profileName}>{me?.username}</div>
            <div className={styles.profileUsername}>@{me?.username}</div>
            {me?.status && <div className={styles.profileUsername}>{me.status}</div>}
            <div className={styles.profileOnlineBadge}>{tr("В сети")}</div>
          </div>
          <div className={styles.subScreen}>
            <div className={styles.subHeader} onClick={() => setScreen('profile')}>
              <span className={styles.subHeaderBack}><ChevronLeft /></span>
              <span className={styles.subHeaderTitle}>{tr("Избранное")}</span>
            </div>
            <div className={styles.mediaGrid}>
              <div style={{ padding: '20px 16px', color: 'var(--text2)', fontSize: 13 }}>
                {tr("Нет сохранённых сообщений")}
              </div>
            </div>
          </div>
        </div>
      </aside>
    );
  }

  return null;
}