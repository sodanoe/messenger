import { useCallback, useLayoutEffect, useRef } from 'react';
import toast from 'react-hot-toast';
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

  const rememberPosition = useCallback(() => {
    const wrap = wrapRef.current;
    if (!wrap) return;
    followTail.current = wrap.scrollHeight - wrap.scrollTop - wrap.clientHeight <= 48;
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
  );
}