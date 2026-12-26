import { tr } from '../../../i18n';
import { useEffect, useRef } from 'react';
import toast from 'react-hot-toast';
import useAppStore from '../../../store/useAppStore';
import { timelineIncoming } from '../../../store/chatSlice';
import { getTimeline, markChatRead } from '../../../services/messages';
import MessageItem from '../MessageItem/MessageItem';
import { useHistoryWindow } from './useHistoryWindow';
import styles from './MessageList.module.css';

export default function MessageList({ matchId, query, onOpenThread, jumpNonce, suppressRead = false, senderAvatars, compact = false }) {
  const messages = useAppStore((s) => s.messages);
  const adminCovered = useAppStore(s => s.adminWorkspaceOpen);
  const nextCursor = useAppStore((s) => s.nextCursor);
  const hasMore = useAppStore((s) => s.hasMore);
  const currentChat = useAppStore((s) => s.currentChat);
  const mergeHistory = useAppStore((s) => s.mergeHistory);
  const chatVersion = useAppStore((s) => s.chatVersion);
  const loading = useRef(null);
  useEffect(() => () => { loading.current?.abort(); loading.current=null; }, []);
  const tailRequest = useAppStore(s => s.tailRequest);
  const { wrapRef, itemsRef, away, before, after, visibleRows, scroll, noteUserScroll, startUserDrag, tail, jump, highlight } =
    useHistoryWindow(messages, hasMore, matchId, tailRequest, jumpNonce);
  const latest = messages.at(-1);
  const id = latest?.id;
  const chatId = currentChat?.id;
  const through = useAppStore(s => s.readThrough[chatId] || 0);
  const me = useAppStore(s => s.me?.id);
  const unread = useAppStore(s => s.chats.find(c => c.id === chatId)?.has_unread);
  const marker = useAppStore(s => s.chats.find(c => c.id === chatId)?.manual_unread_token);
  const openedToken = useAppStore(s => s.openedUnreadToken);
  const manualToClear = marker && openedToken === marker ? marker : null;
  const incoming = latest?.sender_id !== me;
  const isLive = !latest?.replay && (latest?.type === 'new_message' || latest?.type === 'new_group_message');
  const needsRead = Boolean(id && (manualToClear || (id > through && (incoming || unread || timelineIncoming(currentChat) > through))));

  useEffect(() => {
    // A replayed offline message still counts as read when the user has
    // actually opened the visible chat and reached the bottom. Replay is
    // not itself a reason to acknowledge or notify; visibility below is.
    if (!needsRead || !chatId || suppressRead || adminCovered) return;
    let active = true;
    let sending = false;
    let timer;
    function visible() {
      const wrap = wrapRef.current;
      return active && wrap && wrap.clientHeight > 0 && !document.hidden &&
        !away && wrap.scrollHeight - wrap.scrollTop - wrap.clientHeight <= 48 &&
        !useAppStore.getState().adminWorkspaceOpen && useAppStore.getState().chatVersion === chatVersion;
    }
    async function confirm() {
      if (!visible() || sending) return;
      sending = true;
      try {
        const receipt = await markChatRead(chatId,id,manualToClear);
        const state = useAppStore.getState();
        if (state.chatVersion === chatVersion) state.markRead(chatId, receipt?.read_through || id, receipt?.manual_unread_token == null ? manualToClear : null);
      } catch (error) {
        if (active && (!error.status || error.status >= 500)) timer = setTimeout(confirm, 5000);
      } finally {
        sending = false;
      }
    }
    function schedule() {
      clearTimeout(timer);
      if (visible()) timer = setTimeout(confirm, 250);
      else if (active && incoming && isLive && !unread) useAppStore.getState().setChatUnread(chatId, true);
    }
    const box = wrapRef.current;
    const observer = new ResizeObserver(schedule);
    observer.observe(box);
    observer.observe(itemsRef.current);
    box.addEventListener('scroll', schedule);
    window.addEventListener('focus', schedule);
    schedule();
    document.addEventListener('visibilitychange', schedule);
    window.addEventListener('online', schedule);
    return () => {
      active = false;
      observer.disconnect();
      box.removeEventListener('scroll', schedule);
      window.removeEventListener('focus', schedule);
      clearTimeout(timer);
      document.removeEventListener('visibilitychange', schedule);
      window.removeEventListener('online', schedule);
    };
  }, [chatId, chatVersion, id, latest?.replay, needsRead, manualToClear, away, incoming, unread, isLive, wrapRef, itemsRef, suppressRead, adminCovered]);

  async function loadMore() {
    if (!hasMore || !nextCursor || !currentChat || loading.current) return;
    const controller = new AbortController();
    loading.current = controller;
    try {
      const data = await getTimeline(currentChat.id, nextCursor, controller.signal);
      if (controller.signal.aborted || useAppStore.getState().chatVersion !== chatVersion) return;
      mergeHistory(chatVersion, data.messages, data.next_cursor);
    } catch (error) {
      if (!controller.signal.aborted && useAppStore.getState().chatVersion === chatVersion) {
        toast.error(error.message || tr("Не удалось загрузить историю"));
      }
    } finally {
      if (loading.current === controller) loading.current = null;
    }
  }

  function onScroll(event) {
    const box = event.currentTarget;
    if (scroll(box) && box.scrollTop < 80) loadMore();
  }

  return (
    <div className={styles.viewport}>
      <div ref={wrapRef} className={styles.wrap} onScroll={onScroll}
        onWheel={event => { if (event.deltaY) noteUserScroll(); }}
        onTouchMove={noteUserScroll}
        onPointerDown={event => {
          if (event.target === event.currentTarget && event.button === 0) {
            if (event.pointerType === 'mouse') startUserDrag();
            else noteUserScroll();
          }
        }}
        onKeyDown={event => {
          if (['ArrowUp','ArrowDown','PageUp','PageDown','Home','End',' '].includes(event.key) &&
              !event.target.closest?.('button,a,input,textarea,select,video,[contenteditable]')) noteUserScroll();
        }}
        data-message-scroll="" data-loaded={messages.length}>
        {hasMore && (
          <button type="button" className={styles.loadingMore} onClick={loadMore}>
            {tr("Показать предыдущие сообщения")}
          </button>
        )}
        <div aria-hidden="true" style={{ height: before }} />
        <div ref={itemsRef}>
          {visibleRows.map(({ message, day, showSender }) => (
            <div key={message.id} className={styles.item} data-row-id={message.id} data-day={day ? '1' : ''} data-group-start={showSender ? "1" : "0"}>
              {day && <div className={styles.dayDivider}>{day}</div>}
              <MessageItem message={message} query={query} selected={matchId === message.id} onJump={jump} highlighted={highlight === message.id} senderAvatars={senderAvatars} showSender={showSender} compact={compact} onOpenThread={onOpenThread} />
            </div>
          ))}
        </div>
        <div aria-hidden="true" style={{ height: after }} />
      </div>
      {away && (
        <button type="button" className={styles.toLatest} onClick={tail}>
          {needsRead ? tr("Новые сообщения ↓") : tr("Вниз ↓")}
        </button>
      )}
    </div>
  );
}
