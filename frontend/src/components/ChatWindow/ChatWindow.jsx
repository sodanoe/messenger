import { tr, useLanguage } from '../../i18n';
import { formatLastActivity } from '../../utils/presence';
import { isTouchLayout } from '../../utils/viewport';
import { useCallback, useEffect, useRef, useState } from 'react';
import useAppStore from '../../store/useAppStore';
import { getTimeline } from '../../services/messages';
import { markConversationUnread, setChatFavorite } from '../../services/chats';
import { groupIcon, groupKind } from '../../utils/chatPresentation';
import toast from 'react-hot-toast';
import { Avatar } from '../PrivateImage';
import { initials } from '../../utils/format';
import { getAvatarColor } from '../../utils/avatarColor';
import { useMediaUpload } from '../../hooks/useMediaUpload';
import { useGroupAvatars } from '../../hooks/useGroupAvatars';
import MessageList from './MessageList/MessageList';
import MessageSearch from '../MessageSearch';
import MessageInput from './MessageInput/MessageInput';
import ThreadPanel from './ThreadPanel/ThreadPanel';
import GroupInfoModal from '../RightPanel/GroupInfoModal/GroupInfoModal';
import ActionMenu from '../ActionMenu/ActionMenu';
import PinnedPanel from './PinnedPanel';
import styles from './ChatWindow.module.css';

function SearchIcon() {
  return (
    <svg width="18" height="18" viewBox="0 0 24 24" fill="none" stroke="currentColor" strokeWidth="2" strokeLinecap="round" strokeLinejoin="round">
      <circle cx="11" cy="11" r="8" />
      <line x1="21" y1="21" x2="16.65" y2="16.65" />
    </svg>
  );
}

function PinIcon() {
  return <svg width="18" height="18" viewBox="0 0 24 24" fill="none" stroke="currentColor" strokeWidth="1.7" strokeLinecap="round" strokeLinejoin="round" aria-hidden="true">
    <path d="M16 3 21 8l-4 2-3 5-5-5 5-3 2-4ZM9 15l-6 6M8 11l5 5" />
  </svg>;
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
  const language = useLanguage();
  const currentChat = useAppStore(s => s.currentChat);
  const peerInactive = currentChat?.peer_active === false;
  const writeDisabled = Boolean(currentChat?.archived || peerInactive);
  const chatVersion = useAppStore(s => s.chatVersion);
  const messages = useAppStore(s => s.messages);
  const me = useAppStore(s => s.me);
  const chats = useAppStore(s => s.chats);
  const { clearCurrentChat, mergeHistory } = useAppStore.getState();

  const mediaUpload = useMediaUpload();
  const senderAvatars = useGroupAvatars(currentChat);

  const tailRequest = useAppStore(s => s.tailRequest);
  const [unreadBusy, setUnreadBusy] = useState(false);
  const [chatActionsOpen, setChatActionsOpen] = useState(false);
  const [pinsOpen, setPinsOpen] = useState(false);
  const [favoriteBusy, setFavoriteBusy] = useState(false);
  const [isDragging, setIsDragging] = useState(false);
  const [searchQuery, setSearchQuery] = useState('');
  const [fullSearch, setFullSearch] = useState(false);
  const [selectedId, setSelectedId] = useState(null);
  const [threadSelection, setThreadSelection] = useState(null);
  const messageJump = useAppStore(s => s.messageJump);
  const [externalJump, setExternalJump] = useState(null);
  const [jumpLoading, setJumpLoading] = useState(null);
  const initialHistory = useRef(null);
  const [narrow, setNarrow] = useState(() => window.matchMedia('(max-width: 767px)').matches);
  useEffect(() => {
    const query = window.matchMedia('(max-width: 767px)');
    const onChange = () => { setNarrow(query.matches); setChatActionsOpen(false); };
    query.addEventListener('change', onChange);
    return () => query.removeEventListener('change', onChange);
  }, []);
  const mobileOverlay = narrow && (threadSelection?.chatVersion === chatVersion || showContactPanel || showGroupInfo || chatActionsOpen || pinsOpen);

  const openThread = useCallback(rootId => {
    if (isTouchLayout() && document.activeElement?.matches("textarea, input")) document.activeElement.blur();
    setPinsOpen(false);
    setThreadSelection({ chatVersion, rootId });
  }, [chatVersion]);
  const closeThread = useCallback(() => setThreadSelection(null), []);
  const closePins = useCallback(() => setPinsOpen(false), []);

  const touchStartX = useRef(null);
  const touchStartY = useRef(null);
  const dragCounterRef = useRef(0);
  const searchInputRef = useRef(null);

  const liveChat = chats.find(c => c.id === currentChat?.id);
  const isOnline = !peerInactive && currentChat?.type === 'direct' && Boolean(liveChat?.is_online);
  const lastActivity = !isOnline && !peerInactive ? formatLastActivity(liveChat?.last_seen_at, language) : null;
  const presenceLabel = peerInactive ? tr("Аккаунт деактивирован") : (liveChat ?? currentChat)?.peer_is_bot ? tr('Бот') : isOnline ? tr("в сети") : lastActivity
    ? tr(lastActivity.today ? "Был(а) сегодня в {}" : "Был(а) в сети {}", lastActivity.time)
    : tr("не в сети");

  const draft = currentChat?.draft === true;
  const chatId = draft ? null : currentChat?.id;
  const userId = me?.id;
  useEffect(() => {
    if (!chatId || !userId) return;
    const controller = new AbortController();
    const task = getTimeline(chatId,null,controller.signal).then(data => {
      if (!controller.signal.aborted) mergeHistory(chatVersion, data.messages, data.next_cursor, data.sync_cursor);
    }).catch(error => {
      if (!controller.signal.aborted) toast.error(error.message || tr("Не удалось загрузить историю"));
    });
    initialHistory.current = {version:chatVersion, task};
    return () => controller.abort();
  }, [chatId, chatVersion, userId, mergeHistory]);

  // Mention/search navigation pages through the real timeline instead of
  // inserting an isolated older message and corrupting the scroll cursor.
  useEffect(() => {
    if (!messageJump || messageJump.chatId !== chatId) return;
    const { messageId, threadRootId, nonce } = messageJump;
    setSearchOpen(false); setSearchQuery(''); setSelectedId(null); setFullSearch(false); setPinsOpen(false);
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
        let live = useAppStore.getState();
        if (live.syncCursor == null) {
          const page = await getTimeline(chatId, null, controller.signal);
          if (obsolete()) return;
          mergeHistory(chatVersion,page.messages,page.next_cursor,page.sync_cursor);
          live = useAppStore.getState();
        }
        while (!live.messages.some(msg => msg.id === messageId) && live.hasMore && live.nextCursor > messageId) {
          const cursor = live.nextCursor;
          const page = await getTimeline(chatId,cursor,controller.signal);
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
  }, [messageJump, chatId, chatVersion, mergeHistory, setSearchOpen]);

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
      setPinsOpen(false);
    });
    return () => cancelAnimationFrame(frame);
  }, [tailRequest, closeSearch, setShowContactPanel, setShowGroupInfo]);

  function handleDotsClick() {
    setPinsOpen(false);
    if (showContactPanel) {
      setShowContactPanel(false);
    } else {
      closeSearch();
      setShowContactPanel(true);
    }
  }

  function handleSearchClick() {
    setPinsOpen(false);
    if (searchOpen) {
      closeSearch();
    } else {
      setShowContactPanel(false);
      setSearchOpen(true);
    }
  }

  function openPins() {
    if (isTouchLayout() && document.activeElement?.matches("textarea, input")) document.activeElement.blur();
    setThreadSelection(null); setShowContactPanel(false); setShowGroupInfo(false); closeSearch();
    setPinsOpen(true);
  }

  async function markUnread() {
    if (!currentChat || draft || unreadBusy) return;
    const { sessionVersion } = useAppStore.getState();
    setUnreadBusy(true);
    try {
      await markConversationUnread(currentChat.id);
      const state = useAppStore.getState();
      if (state.sessionVersion === sessionVersion && state.chatVersion === chatVersion) {
        clearCurrentChat();
        toast.success(tr("Чат отмечен непрочитанным"));
      }
    } catch (error) { toast.error(error.message); }
    finally { setUnreadBusy(false); }
  }

  async function toggleFavorite() {
    if (!currentChat || draft || favoriteBusy) return;
    setFavoriteBusy(true);
    try { await setChatFavorite(currentChat.id, !currentChat.favorite); }
    catch (error) { toast.error(error.message); }
    finally { setFavoriteBusy(false); }
  }

  function goBack() {
    if (document.activeElement?.matches("textarea, input")) document.activeElement.blur();
    clearCurrentChat();
  }

  function cancelTouch() {
    touchStartX.current = null;
    touchStartY.current = null;
  }

  function handleTouchStart(e) {
    cancelTouch();
    // Only an intentional edge gesture navigates back; swiping across
    // text, code, images, controls or reaction pickers does not close chat.
    if (!isTouchLayout() || e.touches.length !== 1 || e.touches[0].clientX > 24 ||
        e.target.closest('button, input, textarea, a, pre, code, [contenteditable], [role="dialog"]')) return;
    touchStartX.current = e.touches[0].clientX;
    touchStartY.current = e.touches[0].clientY;
  }

  function handleTouchEnd(e) {
    if (touchStartX.current === null) return;
    const dx = e.changedTouches[0].clientX - touchStartX.current;
    const dy = Math.abs(e.changedTouches[0].clientY - touchStartY.current);
    cancelTouch();
    if (dx > 90 && dy < Math.min(60, dx / 2)) goBack();
  }

  function onDragEnter(e) {
    e.preventDefault();
    if (!writeDisabled && [...(e.dataTransfer?.types || [])].includes('Files')) {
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
    if (f && !writeDisabled)
      mediaUpload.handleFile(f);
  }

  if (!currentChat) {
    return (
      <div className={`${styles.area} chat-area`}>
        <div className={styles.placeholder}>
          <div className={styles.placeholderIcon}>💬</div>
          <div>{tr("Выбери диалог или найди сотрудника")}</div>
        </div>
      </div>
    );
  }

  const hasMessages = Boolean(messages.length || chats.find(chat => chat.id === currentChat.id)?.last_message_id);
  const favoriteLabel = tr(currentChat.favorite ? 'Убрать из избранного' : 'Добавить в избранное');
  const profileLabel = tr(currentChat.type === 'group' ? "Профиль группы" : "Профиль пользователя");
  const chatActions = [
    {key:'profile', label:profileLabel, icon:'◎', run:handleDotsClick},
    {key:'pins', label:tr("Закреплённые сообщения"), icon:<PinIcon/>, run:openPins},
    {key:'favorite', label:favoriteLabel, icon:currentChat.favorite ? '★' : '☆', disabled:favoriteBusy, run:toggleFavorite},
    ...(hasMessages ? [{key:'unread', label:tr("Отметить непрочитанным"), icon:'✉', disabled:unreadBusy, run:markUnread}] : []),
  ];

  return (
    <div
      className={`${styles.area} chat-area`}
      onTouchStart={handleTouchStart}
      onTouchEnd={handleTouchEnd}
      onTouchCancel={cancelTouch}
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
          <Avatar path={currentChat.avatar_url}>{currentChat.type === 'group' ? groupIcon(currentChat.channel) : initials(currentChat.name)}</Avatar>
        </div>
        <div className={styles.headerInfo}>
          {draft ? <span className={styles.chatName}>{currentChat.name}</span> :
            <button type="button" className={styles.chatName} title={tr("К последнему сообщению")}
              onClick={() => useAppStore.getState().setCurrentChat(currentChat)}>{currentChat.name}</button>}
          {currentChat.type === 'direct' && !draft && (
            <div className={`${styles.status} ${isOnline ? styles.online : ''}`}>
              <span title={presenceLabel}>{presenceLabel}</span>
            </div>
          )}
          {draft && <div className={styles.status}>{tr('Новый диалог')}</div>}
          {currentChat.type === 'group' && (
            <div className={styles.status}>{groupKind(currentChat.channel,true)}</div>
          )}
        </div>
        <div className={styles.headerActions}>
          {draft ? <button type="button" className={styles.headerBtn} title={tr('Закрыть черновик')} aria-label={tr('Закрыть черновик')} onClick={goBack}>✕</button> : <>
          {!narrow && <button type="button" className={styles.headerBtn} aria-pressed={Boolean(currentChat.favorite)}
            title={tr(currentChat.favorite ? 'Убрать из избранного' : 'Добавить в избранное')}
            aria-label={tr(currentChat.favorite ? 'Убрать из избранного' : 'Добавить в избранное')}
            disabled={favoriteBusy} onClick={toggleFavorite}>
            <svg width="18" height="18" viewBox="0 0 24 24" fill={currentChat.favorite ? "currentColor" : "none"} stroke="currentColor" strokeWidth="1.7" strokeLinejoin="round" aria-hidden="true">
              <path d="m12 3 2.8 5.7 6.2.9-4.5 4.4 1.1 6.2L12 17.3 6.4 20.2l1.1-6.2L3 9.6l6.2-.9L12 3Z"/>
            </svg>
          </button>}
          {!narrow && hasMessages && <button type="button" className={styles.headerBtn}
            aria-label={tr("Отметить непрочитанным")} title={tr("Отметить непрочитанным")} disabled={unreadBusy} onClick={markUnread}>
            <svg width="18" height="18" viewBox="0 0 24 24" fill="none" stroke="currentColor" strokeWidth="1.7" strokeLinejoin="round" aria-hidden="true">
              <path d="M21 13v6H3V5h13M3 6l9 7 3-2.2"/><circle cx="20" cy="5" r="3" fill="currentColor" stroke="none"/>
            </svg>
          </button>}
          {!narrow && <button type="button" className={styles.headerBtn} title={tr("Закреплённые сообщения")} aria-label={tr("Закреплённые сообщения")} onClick={openPins}><PinIcon /></button>}
          <button type="button" className={styles.headerBtn} title={tr("Треды")} aria-label={tr("Треды")} onClick={() => openThread(null)}>☰</button>
          <button
            className={`${styles.headerBtn} ${searchOpen ? styles.active : ''}`}
            onClick={handleSearchClick}
            title={tr("Поиск по сообщениям")}
          >
            <SearchIcon />
          </button>
            <button
              className={`${styles.headerBtn} ${showContactPanel ? styles.menuActive : ''}`}
              onClick={() => narrow ? setChatActionsOpen(true) : handleDotsClick()}
              aria-label={narrow ? tr("Действия чата") : profileLabel}
              aria-haspopup={narrow ? "dialog" : undefined}
              aria-expanded={narrow ? chatActionsOpen : undefined}
              title={narrow ? tr("Действия чата") : profileLabel}
            >
              <DotsIcon />
            </button>
          </>}
        </div>
      </div>

      {narrow && !draft && chatActionsOpen && <ActionMenu compact title={tr("Действия чата")} actions={chatActions} onClose={() => setChatActionsOpen(false)} />}

      {!draft && searchOpen && (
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

      {!draft && searchOpen && fullSearch && <div className={styles.fullSearchResults}>
        <MessageSearch query={searchQuery} chatId={chatId} onOpen={item => useAppStore.getState().requestMessageJump(chatId,item.message_id,item.thread_root_id)} />
      </div>}
      {jumpLoading === chatVersion && <div role="status" className={styles.jumpLoading}>{tr('Загружаю сообщение…')}</div>}
      {draft ? <div className={styles.placeholder}>{tr("Первое сообщение создаст диалог")}</div> : <MessageList query={q} matchId={matchId ?? (externalJump?.chatVersion === chatVersion ? externalJump.id : null)} jumpNonce={externalJump?.nonce} suppressRead={jumpLoading === chatVersion || Boolean(mobileOverlay)} key={`list-${chatVersion}`} senderAvatars={senderAvatars} compact={narrow} onOpenThread={openThread} />}
      {writeDisabled ? <div role="status" className={styles.archivedNotice}>{tr(peerInactive ? 'Аккаунт деактивирован. Отправка недоступна.' : 'Чат архивирован. Доступно только чтение.')}</div> :
        <MessageInput key={`input-${chatVersion}`} mediaUpload={mediaUpload} searchOpen={searchOpen || Boolean(mobileOverlay)} />}

      {isDragging && !writeDisabled && (
        <div className={styles.dropOverlay}>
          <div className={styles.dropBox}>
            <svg width="48" height="48" viewBox="0 0 24 24" fill="none" stroke="currentColor" strokeWidth="1.5" strokeLinecap="round" strokeLinejoin="round">
              <path d="M21.44 11.05l-9.19 9.19a6 6 0 01-8.49-8.49l9.19-9.19a4 4 0 015.66 5.66L9.41 17.41a2 2 0 01-2.83-2.83l8.49-8.48" />
            </svg>
            <div className={styles.dropTitle}>{tr("Отпустите файл")}</div>
            <div className={styles.dropSub}>{tr("Файл будет прикреплён к сообщению")}</div>
          </div>
        </div>
      )}

      {!draft && pinsOpen && <PinnedPanel chatId={chatId} onClose={closePins} onOpen={item => { closePins(); useAppStore.getState().requestMessageJump(chatId,item.message_id,item.thread_root_id); }} />}
      {!draft && threadSelection?.chatVersion === chatVersion && <ThreadPanel key={`${chatVersion}-${threadSelection.rootId ?? 'directory'}-${threadSelection.nonce ?? ''}`} chatId={chatId} senderAvatars={senderAvatars} initialRootId={threadSelection.rootId} initialMessageId={threadSelection.targetId} compact={narrow} onClose={closeThread} />}

      {!draft && showGroupInfo && (
        <GroupInfoModal onClose={() => setShowGroupInfo(false)} />
      )}
    </div>
  );
}