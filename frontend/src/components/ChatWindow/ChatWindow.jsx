import { tr } from '../../i18n';
import { useCallback, useEffect, useRef, useState } from 'react';
import useAppStore from '../../store/useAppStore';
import { getMessages } from '../../services/contacts';
import { getGroupMessages } from '../../services/groups';
import toast from 'react-hot-toast';
import { Avatar } from '../PrivateImage';
import { initials } from '../../utils/format';
import { getAvatarColor } from '../../utils/avatarColor';
import { useMediaUpload } from '../../hooks/useMediaUpload';
import MessageList from './MessageList/MessageList';
import MessageSearch from '../MessageSearch';
import MessageInput from './MessageInput/MessageInput';
import ThreadPanel from './ThreadPanel/ThreadPanel';
import GroupInfoModal from '../RightPanel/GroupInfoModal/GroupInfoModal';
import styles from './ChatWindow.module.css';

function SearchIcon() {
  return (
    <svg width="18" height="18" viewBox="0 0 24 24" fill="none" stroke="currentColor" strokeWidth="2" strokeLinecap="round" strokeLinejoin="round">
      <circle cx="11" cy="11" r="8" />
      <line x1="21" y1="21" x2="16.65" y2="16.65" />
    </svg>
  );
}

function DotsIcon() {
  return (
    <svg width="18" height="18" viewBox="0 0 24 24" fill="none" stroke="currentColor" strokeWidth="2" strokeLinecap="round" strokeLinejoin="round">
      <circle cx="12" cy="5" r="1" fill="currentColor" />
      <circle cx="12" cy="12" r="1" fill="currentColor" />
      <circle cx="12" cy="19" r="1" fill="currentColor" />
    </svg>
  );
}

function MembersIcon({ size = 18 }) {
  return (
    <svg width={size} height={size} viewBox="0 0 20 20" fill="none">
      <circle cx="7" cy="7" r="2.8" stroke="currentColor" strokeWidth="1.5" />
      <circle cx="13" cy="7" r="2.8" stroke="currentColor" strokeWidth="1.5" />
      <path d="M1 17c0-3 2.5-4.8 6-4.8h6c3.5 0 6 1.8 6 4.8" stroke="currentColor" strokeWidth="1.5" strokeLinecap="round" />
    </svg>
  );
}

function ChevronUp() {
  return (
    <svg width="16" height="16" viewBox="0 0 24 24" fill="none" stroke="currentColor" strokeWidth="2" strokeLinecap="round" strokeLinejoin="round">
      <polyline points="18 15 12 9 6 15" />
    </svg>
  );
}

function ChevronDown() {
  return (
    <svg width="16" height="16" viewBox="0 0 24 24" fill="none" stroke="currentColor" strokeWidth="2" strokeLinecap="round" strokeLinejoin="round">
      <polyline points="6 9 12 15 18 9" />
    </svg>
  );
}

export default function ChatWindow({
  showContactPanel,
  setShowContactPanel,
  searchOpen,
  setSearchOpen,
  showGroupInfo,
  setShowGroupInfo,
}) {
  const currentChat = useAppStore(s => s.currentChat);
  const chatVersion = useAppStore(s => s.chatVersion);
  const messages = useAppStore(s => s.messages);
  const me = useAppStore(s => s.me);
  const chats = useAppStore(s => s.chats);
  const { clearCurrentChat, mergeHistory } = useAppStore.getState();

  const mediaUpload = useMediaUpload();

  const tailRequest = useAppStore(s => s.tailRequest);
  const [isDragging, setIsDragging] = useState(false);
  const [searchQuery, setSearchQuery] = useState('');
  const [fullSearch, setFullSearch] = useState(false);
  const [selectedId, setSelectedId] = useState(null);
  const [threadSelection, setThreadSelection] = useState(null);
  const messageJump = useAppStore(s => s.messageJump);
  const [externalJump, setExternalJump] = useState(null);
  const [jumpLoading, setJumpLoading] = useState(null);
  const initialHistory = useRef(null);
  const openThread = useCallback(rootId => setThreadSelection({ chatVersion, rootId }), [chatVersion]);
  const closeThread = useCallback(() => setThreadSelection(null), []);

  const touchStartX = useRef(null);
  const touchStartY = useRef(null);
  const dragCounterRef = useRef(0);
  const searchInputRef = useRef(null);

  const isOnline =
    currentChat?.type === 'direct'
      ? (chats?.find((c) => c.id === currentChat.id)?.is_online ?? currentChat.is_online)
      : false;

  const chatId = currentChat?.id;
  const chatType = currentChat?.type;
  const userId = me?.id;
  useEffect(() => {
    if (!chatId || !userId) return;
    let active = true;
    const load = chatType === 'direct' ? getMessages : getGroupMessages;
    const task = load(chatId).then(data => {
      if (active) mergeHistory(chatVersion, data.messages, data.next_cursor, data.sync_cursor);
    }).catch(error => {
      if (active) toast.error(error.message || tr("Не удалось загрузить историю"));
    });
    initialHistory.current = {version:chatVersion, task};
    return () => { active = false; };
  }, [chatId, chatType, chatVersion, userId, mergeHistory]);

  // Mention/search navigation pages through the real timeline instead of
  // inserting an isolated older message and corrupting the scroll cursor.
  useEffect(() => {
    if (!messageJump || messageJump.chatId !== chatId) return;
    const { messageId, threadRootId, nonce } = messageJump;
    setSearchOpen(false); setSearchQuery(''); setSelectedId(null); setFullSearch(false);
    const state = useAppStore.getState();
    if (threadRootId != null) {
      setThreadSelection({chatVersion, rootId:threadRootId, targetId:messageId, nonce});
      state.clearMessageJump(nonce);
      return;
    }
    const controller = new AbortController();
    const obsolete = () => controller.signal.aborted || useAppStore.getState().chatVersion !== chatVersion || useAppStore.getState().messageJump?.nonce !== nonce;
    async function jump() {
      setJumpLoading(chatVersion);
      setThreadSelection(null);
      try {
        if (initialHistory.current?.version === chatVersion) await initialHistory.current.task;
        if (obsolete()) return;
        const load = chatType === 'direct' ? getMessages : getGroupMessages;
        let live = useAppStore.getState();
        if (live.syncCursor == null) {
          const page = await load(chatId, null, controller.signal);
          if (obsolete()) return;
          mergeHistory(chatVersion,page.messages,page.next_cursor,page.sync_cursor);
          live = useAppStore.getState();
        }
        while (!live.messages.some(msg => msg.id === messageId) && live.hasMore && live.nextCursor > messageId) {
          const cursor = live.nextCursor;
          const page = await load(chatId,cursor,controller.signal);
          if (obsolete()) return;
          // Do not move the cursor backwards if normal scrolling fetched this page too.
          if (useAppStore.getState().nextCursor === cursor) mergeHistory(chatVersion,page.messages,page.next_cursor);
          live = useAppStore.getState();
          if (live.nextCursor != null && live.nextCursor >= cursor) break;
        }
        if (live.messages.some(msg => msg.id === messageId)) setExternalJump({chatVersion,id:messageId,nonce});
        else toast.error(tr('Сообщение недоступно'));
      } catch (error) { if (!obsolete()) toast.error(error.message || tr('Сообщение недоступно')); }
      finally {
        if (!obsolete()) { setJumpLoading(null); useAppStore.getState().clearMessageJump(nonce); }
      }
    }
    jump();
    return () => controller.abort();
  }, [messageJump, chatId, chatType, chatVersion, mergeHistory, setSearchOpen]);

  const q = searchOpen && !fullSearch ? searchQuery.trim().toLowerCase() : "";
  const searchResults = q ? messages.filter(m => m.content?.toLowerCase().includes(q)) : [];
  const searchIndex = Math.max(0, searchResults.findIndex(m => m.id === selectedId));
  const matchId = searchResults[searchIndex]?.id;

  useEffect(() => {
    if (searchOpen) searchInputRef.current?.focus();
  }, [searchOpen]);

  const closeSearch = useCallback(() => {
    setSearchOpen(false);
    setSearchQuery('');
    setSelectedId(null);
    setFullSearch(false);
  }, [setSearchOpen]);

  useEffect(() => {
    function onKey(e) {
      if (e.key === 'Escape' && searchOpen) closeSearch();
    }
    document.addEventListener('keydown', onKey);
    return () => document.removeEventListener('keydown', onKey);
  }, [searchOpen, closeSearch]);

  useEffect(() => {
    const frame = requestAnimationFrame(() => {
      closeSearch();
      setShowContactPanel(false);
      setShowGroupInfo(false);
    });
    return () => cancelAnimationFrame(frame);
  }, [tailRequest, closeSearch, setShowContactPanel, setShowGroupInfo]);

  function handleDotsClick() {
    if (showContactPanel) {
      setShowContactPanel(false);
    } else {
      closeSearch();
      setShowContactPanel(true);
    }
  }

  function handleSearchClick() {
    if (searchOpen) {
      closeSearch();
    } else {
      setShowContactPanel(false);
      setSearchOpen(true);
    }
  }

  function goBack() { clearCurrentChat(); }

  function handleTouchStart(e) {
    touchStartX.current = e.touches[0].clientX;
    touchStartY.current = e.touches[0].clientY;
  }

  function handleTouchEnd(e) {
    if (touchStartX.current === null) return;
    const dx = e.changedTouches[0].clientX - touchStartX.current;
    const dy = Math.abs(e.changedTouches[0].clientY - touchStartY.current);
    if (dx > 80 && dy < 60) goBack();
    touchStartX.current = null;
    touchStartY.current = null;
  }

  function onDragEnter(e) {
    e.preventDefault();
    if ([...(e.dataTransfer?.types || [])].includes('Files')) {
      dragCounterRef.current++;
      setIsDragging(true);
    }
  }

  function onDragLeave(e) {
    e.preventDefault();
    dragCounterRef.current--;
    if (dragCounterRef.current === 0) setIsDragging(false);
  }

  function onDragOver(e) { e.preventDefault(); }

  function onDrop(e) {
    e.preventDefault();
    dragCounterRef.current = 0;
    setIsDragging(false);
    const f = e.dataTransfer?.files?.[0];
    if (f && (f.type.startsWith('image/') || f.name.match(/\.(heic|heif)$/i)))
      mediaUpload.handleFile(f);
  }

  if (!currentChat) {
    return (
      <div className={`${styles.area} chat-area`}>
        <div className={styles.placeholder}>
          <div className={styles.placeholderIcon}>💬</div>
          <div>{tr("Выбери контакт или найди пользователя")}</div>
        </div>
      </div>
    );
  }

  return (
    <div
      className={`${styles.area} chat-area`}
      onTouchStart={handleTouchStart}
      onTouchEnd={handleTouchEnd}
      onDragEnter={onDragEnter}
      onDragLeave={onDragLeave}
      onDragOver={onDragOver}
      onDrop={onDrop}
    >
      <div className={styles.header}>
        <button className={styles.backBtn} onClick={goBack}>‹</button>
        <div
          className={`${styles.avatar} ${currentChat.type === 'group' ? styles.groupAvatar : ''}`}
          style={currentChat.type !== 'group' ? { background: getAvatarColor(currentChat.name) } : {}}
        >
          <Avatar path={currentChat.avatar_url}>{currentChat.type === 'group' ? '#' : initials(currentChat.name)}</Avatar>
        </div>
        <div className={styles.headerInfo}>
          <button type="button" className={styles.chatName} title={tr("К последнему сообщению")}
            onClick={() => useAppStore.getState().setCurrentChat(currentChat)}>{currentChat.name}</button>
          {currentChat.type === 'direct' && (
            <div className={`${styles.status} ${isOnline ? styles.online : ''}`}>
              {isOnline ? tr("в сети") : tr("не в сети")}
            </div>
          )}
          {currentChat.type === 'group' && (
            <div className={styles.status}>{currentChat.channel ? `#${currentChat.channel.slug} · ${tr(currentChat.channel.visibility === 'private' ? "Приватный канал" : "Публичный канал")}` : tr("групповой чат")}</div>
          )}
        </div>
        <div className={styles.headerActions}>
          <button type="button" className={styles.headerBtn} title={tr("Треды")} aria-label={tr("Треды")} onClick={() => openThread(null)}>☰</button>
          <button
            className={`${styles.headerBtn} ${searchOpen ? styles.active : ''}`}
            onClick={handleSearchClick}
            title={tr("Поиск по сообщениям")}
          >
            <SearchIcon />
          </button>
          {currentChat.type === 'group' && (
            <button
              className={`${styles.headerBtn} ${showGroupInfo ? styles.active : ''}`}
              onClick={() => setShowGroupInfo((v) => !v)}
              title={tr("Участники")}
            >
              <MembersIcon />
            </button>
          )}
            <button
              className={`${styles.headerBtn} ${showContactPanel ? styles.menuActive : ''}`}
              onClick={handleDotsClick}
              title={currentChat.type === 'group' ? tr("Профиль группы") : tr("Профиль контакта")}
            >
              <DotsIcon />
            </button>
        </div>
      </div>

      {searchOpen && (
        <div className={styles.searchBar}>
          <input
            ref={searchInputRef}
            className={styles.searchBarInput}
            placeholder={tr("Поиск по сообщениям...")}
            value={searchQuery}
            maxLength={128}
            onKeyDown={event => {
              if (event.key !== 'Enter' || !searchResults.length || event.nativeEvent.isComposing) return;
              event.preventDefault();
              const count = searchResults.length;
              setSelectedId(searchResults[(searchIndex + (event.shiftKey ? -1 : 1) + count) % count].id);
            }}
            onChange={(e) => { setSearchQuery(e.target.value); setSelectedId(null); }}
          />
          {searchResults.length > 0 && (
            <span className={styles.searchBarCount}>
              {searchIndex + 1}/{searchResults.length}
            </span>
          )}
          <div className={styles.searchBarNav}>
            <button
              className={styles.searchNavBtn}
              aria-label={tr("Предыдущее совпадение")}
              onClick={() => setSelectedId(searchResults[searchIndex - 1]?.id)}
              disabled={searchIndex === 0}
            >
              <ChevronUp />
            </button>
            <button
              className={styles.searchNavBtn}
              aria-label={tr("Следующее совпадение")}
              onClick={() => setSelectedId(searchResults[searchIndex + 1]?.id)}
              disabled={searchIndex >= searchResults.length - 1}
            >
              <ChevronDown />
            </button>
          </div>
          <button type="button" className={styles.fullSearchButton} aria-pressed={fullSearch} onClick={() => setFullSearch(v => !v)}>{tr(fullSearch ? 'Загруженные' : 'Вся история')}</button>
          <button className={styles.searchCloseBtn} onClick={closeSearch}>✕</button>
        </div>
      )}

      {searchOpen && fullSearch && <div className={styles.fullSearchResults}>
        <MessageSearch query={searchQuery} chatId={chatId} onOpen={item => useAppStore.getState().requestMessageJump(chatId,item.message_id,item.thread_root_id)} />
      </div>}
      {jumpLoading === chatVersion && <div role="status" className={styles.jumpLoading}>{tr('Загружаю сообщение…')}</div>}
      <MessageList query={q} matchId={matchId ?? (externalJump?.chatVersion === chatVersion ? externalJump.id : null)} jumpNonce={externalJump?.nonce} suppressRead={jumpLoading === chatVersion} key={`list-${chatVersion}`} onOpenThread={openThread} />
      <MessageInput key={`input-${chatVersion}`} mediaUpload={mediaUpload} searchOpen={searchOpen} />

      {isDragging && (
        <div className={styles.dropOverlay}>
          <div className={styles.dropBox}>
            <svg width="48" height="48" viewBox="0 0 24 24" fill="none" stroke="currentColor" strokeWidth="1.5" strokeLinecap="round" strokeLinejoin="round">
              <path d="M21.44 11.05l-9.19 9.19a6 6 0 01-8.49-8.49l9.19-9.19a4 4 0 015.66 5.66L9.41 17.41a2 2 0 01-2.83-2.83l8.49-8.48" />
            </svg>
            <div className={styles.dropTitle}>{tr("Отпустите файл")}</div>
            <div className={styles.dropSub}>{tr("Изображение будет прикреплено к сообщению")}</div>
          </div>
        </div>
      )}

      {threadSelection?.chatVersion === chatVersion && <ThreadPanel key={`${chatVersion}-${threadSelection.rootId ?? 'directory'}-${threadSelection.nonce ?? ''}`} chatId={chatId} initialRootId={threadSelection.rootId} initialMessageId={threadSelection.targetId} onClose={closeThread} />}

      {showGroupInfo && (
        <GroupInfoModal onClose={() => setShowGroupInfo(false)} />
      )}
    </div>
  );
}