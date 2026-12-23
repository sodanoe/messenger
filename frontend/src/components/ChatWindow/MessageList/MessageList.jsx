import { useCallback, useEffect, useLayoutEffect, useRef, useState } from 'react';
import toast from 'react-hot-toast';
import { api } from '../../../services/api';
import useAppStore from '../../../store/useAppStore';
import { getMessages } from '../../../services/contacts';
import { getGroupMessages } from '../../../services/groups';
import MessageItem from '../MessageItem/MessageItem';
import { fmtDay } from '../../../utils/format';
import styles from './MessageList.module.css';

export default function MessageList() {
  const messages = useAppStore((s) => s.messages);
  const nextCursor = useAppStore((s) => s.nextCursor);
  const hasMore = useAppStore((s) => s.hasMore);
  const currentChat = useAppStore((s) => s.currentChat);
  const mergeHistory = useAppStore((s) => s.mergeHistory);
  const chatVersion = useAppStore((s) => s.chatVersion);
  const wrapRef = useRef(null);
  const itemsRef = useRef(null);
  const loading = useRef(false);
  const anchor = useRef(null);
  const followTail = useRef(true);
  const appliedScroll = useRef(null);
  const [away, setAway] = useState(false);
  const latest = messages.at(-1);
  const id = latest?.id;
  const chatId = currentChat?.id;
  const through = useAppStore(s => s.readThrough[chatId] || 0);
  const me = useAppStore(s => s.me?.id);
  const unread = useAppStore(s => s.chats.find(c => c.id === chatId)?.has_unread);
  const incoming = latest?.sender_id !== me;
  const isLive = latest?.type === 'new_message' || latest?.type === 'new_group_message';
  const needsRead = Boolean(id > through && ((incoming && isLive) || unread));

  useEffect(() => {
    if (!needsRead || !chatId || latest?.replay) return;
    let active = true;
    let sending = false;
    let timer;
    function visible() {
      const wrap = wrapRef.current;
      return active && wrap && wrap.clientHeight > 0 && !document.hidden &&
        followTail.current && wrap.scrollHeight - wrap.scrollTop - wrap.clientHeight <= 48 &&
        useAppStore.getState().chatVersion === chatVersion;
    }
    async function confirm() {
      if (!visible() || sending) return;
      sending = true;
      try {
        await api('/chats/' + chatId + '/read', 'POST', { message_id: id });
        const state = useAppStore.getState();
        if (state.chatVersion === chatVersion) state.markRead(chatId, id);
      } catch (error) {
        if (active && (!error.status || error.status >= 500)) timer = setTimeout(confirm, 5000);
      } finally {
        sending = false;
      }
    }
    function schedule() {
      clearTimeout(timer);
      if (visible()) timer = setTimeout(confirm, 250);
      else if (active && incoming && !unread) useAppStore.getState().setChatUnread(chatId, true);
    }
    schedule();
    document.addEventListener('visibilitychange', schedule);
    window.addEventListener('online', schedule);
    return () => {
      active = false;
      clearTimeout(timer);
      document.removeEventListener('visibilitychange', schedule);
      window.removeEventListener('online', schedule);
    };
  }, [chatId, chatVersion, id, latest?.replay, needsRead, away, incoming, unread]);

  const rememberPosition = useCallback(() => {
    const wrap = wrapRef.current;
    if (!wrap) return;
    followTail.current = wrap.scrollHeight - wrap.scrollTop - wrap.clientHeight <= 48;
    setAway(!followTail.current);
    if (followTail.current) {
      anchor.current = null;
      return;
    }
    const top = wrap.getBoundingClientRect().top;
    // Ищем первое видимое сообщение даже при переменной высоте строк.
    const rows = itemsRef.current.children;
    let left = 0, right = rows.length;
    while (left < right) {
      const mid = (left + right) >> 1;
      if (rows[mid].getBoundingClientRect().bottom <= top) left = mid + 1;
      else right = mid;
    }
    while (rows[left] && !rows[left].hasAttribute('data-msg-id')) left++;
    const node = rows[left];
    anchor.current = node ? { node, offset: node.getBoundingClientRect().top - top } : null;
  }, []);

  const restorePosition = useCallback(() => {
    const wrap = wrapRef.current;
    if (!wrap) return;
    const prev = wrap.scrollTop;
    if (followTail.current) {
      wrap.scrollTop = wrap.scrollHeight;
    } else if (anchor.current?.node.isConnected) {
      const { node, offset } = anchor.current;
      const delta = node.getBoundingClientRect().top - wrap.getBoundingClientRect().top - offset;
      if (Math.abs(delta) >= 0.5) wrap.scrollTop += delta;
    } else {
      rememberPosition();
    }
    if (wrap.scrollTop !== prev) appliedScroll.current = wrap.scrollTop;
  }, [rememberPosition]);

  useLayoutEffect(restorePosition, [messages, restorePosition]);

  useLayoutEffect(() => {
    // Картинки, шрифты и смена ширины могут изменить высоту уже после рендера.
    const observer = new ResizeObserver(restorePosition);
    observer.observe(itemsRef.current);
    observer.observe(wrapRef.current);
    return () => observer.disconnect();
  }, [restorePosition]);

  async function loadMore() {
    if (!hasMore || !nextCursor || !currentChat || loading.current) return;
    loading.current = true;
    try {
      const load = currentChat.type === 'direct' ? getMessages : getGroupMessages;
      const data = await load(currentChat.id, nextCursor);
      if (useAppStore.getState().chatVersion !== chatVersion) return;
      // Пока шёл запрос, пользователь мог продолжить прокрутку.
      rememberPosition();
      mergeHistory(chatVersion, data.messages, data.next_cursor);
    } catch (error) {
      if (useAppStore.getState().chatVersion === chatVersion) {
        toast.error(error.message || 'Не удалось загрузить историю');
      }
    } finally {
      loading.current = false;
    }
  }

  function onScroll(event) {
    // Собственная прокрутка приходит асинхронно, иногда уже после декодирования фото.
    const expected = appliedScroll.current;
    appliedScroll.current = null;
    if (event.currentTarget.scrollTop === expected) return;
    rememberPosition();
    if (event.currentTarget.scrollTop < 80) loadMore();
  }

  const grouped = [];
  let lastDay = null;
  for (const m of messages) {
    const day = fmtDay(m.created_at);
    if (day !== lastDay) {
      grouped.push({ type: 'divider', day, key: `d-${m.created_at}` });
      lastDay = day;
    }
    grouped.push({
      type: 'message',
      msg: m,
      key: m.id ?? `tmp-${m.created_at}`,
    });
  }

  return (
    <div className={styles.viewport}>
      <div ref={wrapRef} className={styles.wrap} onScroll={onScroll}>
        <div ref={itemsRef} className={styles.items}>
          {hasMore && (
            <button type="button" className={styles.loadingMore} onClick={loadMore}>Показать предыдущие сообщения</button>
          )}
          {grouped.map((item) =>
            item.type === 'divider' ? (
              <div key={item.key} className={styles.dayDivider}>
                {item.day}
              </div>
            ) : (
              <MessageItem key={item.key} message={item.msg} />
            ),
          )}
        </div>
      </div>
      {away && (
        <button type="button" className={styles.toLatest} onClick={() => {
          followTail.current = true;
          anchor.current = null;
          setAway(false);
          restorePosition();
        }}>
          {needsRead ? 'Новые сообщения ↓' : 'Вниз ↓'}
        </button>
      )}
    </div>
  );
}