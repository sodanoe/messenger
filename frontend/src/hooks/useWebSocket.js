import { useEffect, useRef } from 'react';
import { API_BASE } from '../config';
import { api } from '../services/api';
import { getMessages } from '../services/contacts';
import useAppStore from '../store/useAppStore';
import { createMessageEditedHandler, handleNewMessage } from '../utils/wsMessageEvents.js';
import { useNotifications } from './useNotifications';
import toast from 'react-hot-toast';

export function useWebSocket() {
  const wsRef = useRef(null);
  const unsubscribeEdits = useRef(null);
  const reconnectTimer = useRef(null);
  const heartbeatTimer = useRef(null);
  const reconnectDelay = useRef(3000);
  const opened = useRef(false);

  const { notifyUser } = useNotifications();
  const { token } = useAppStore();

  function wsClose() {
    unsubscribeEdits.current?.();
    unsubscribeEdits.current = null;
    clearInterval(heartbeatTimer.current);
    clearTimeout(reconnectTimer.current);
    if (wsRef.current) {
      wsRef.current.onclose = null;
      wsRef.current.close();
      wsRef.current = null;
    }
  }

  async function connectWS() {
    wsClose();

    let ticket;
    try {
      const data = await api('/auth/ws/ticket', 'POST');
      ticket = data.ticket;
    } catch {
      if (useAppStore.getState().token) {
        reconnectTimer.current = setTimeout(connectWS, reconnectDelay.current);
        reconnectDelay.current = Math.min(reconnectDelay.current * 1.5, 30000);
      }
      return;
    }

    const wsBase = API_BASE().replace(/^http/, 'ws');
    const ws = new WebSocket(`${wsBase}/ws?ticket=${ticket}`);
    wsRef.current = ws;

    // Scope edit watchers to this socket. Unsubscribing stops new refreshes,
    // but an edit GET already in flight must also be fenced at the store write.
    const handleMessageEdited = createMessageEditedHandler({
      getState: useAppStore.getState,
      setState(update) {
        if (wsRef.current === ws) useAppStore.setState(update);
      },
      subscribe(listener) {
        const unsubscribe = useAppStore.subscribe(listener);
        unsubscribeEdits.current = unsubscribe;
        return unsubscribe;
      },
    }, getMessages);

    ws.onopen = () => {
      if (wsRef.current !== ws) return;
      if (opened.current) void useAppStore.getState().recoverHistory?.(getMessages);
      opened.current = true;
      reconnectDelay.current = 3000;
      heartbeatTimer.current = setInterval(() => {
        if (ws.readyState === WebSocket.OPEN) ws.send('ping');
      }, 20000);
    };

    ws.onmessage = ({ data }) => {
      if (wsRef.current !== ws) return;
      let msg;
      try {
        msg = JSON.parse(data);
      } catch {
        return;
      }

      if (msg.type === 'message_edited') {
        void handleMessageEdited(msg);
        return;
      }

      const store = useAppStore.getState();
      const chat = store.currentChat;

      handleNewMessage(msg, store, notifyUser);

      // ── Реакции ──────────────────────────────────────────
      if (msg.type === 'reaction_update' || msg.type === 'group_reaction_update') {
        store.updateMessageReactions(msg.message_id, msg.reactions);
      }

      // ── Удаление сообщения ───────────────────────────────
      if (msg.type === 'message_deleted' || msg.type === 'group_message_deleted') {
        store.removeMessage(msg.message_id);
      }

      // ── Удаление группы (для всех участников) ────────────
      if (msg.type === 'chat_deleted') {
        const targetChat = store.chats.find(c => c.id === msg.chat_id);
        if (targetChat?.type === 'group') {
          toast(`Группа «${targetChat.name}» удалена`);
        }
        store.setChats(store.chats.filter(c => c.id !== msg.chat_id));
        if (chat?.id === msg.chat_id) {
          store.clearCurrentChat();
        }
      }

      // ── Тебя удалили из группы ───────────────────────────
      if (msg.type === 'member_removed') {
        const targetChat = store.chats.find(c => c.id === msg.chat_id);
        const name = msg.chat_name || targetChat?.name || 'Группа';
        toast(`Вас удалили из группы «${name}»`);
        store.setChats(store.chats.filter(c => c.id !== msg.chat_id));
        if (chat?.id === msg.chat_id) {
          store.clearCurrentChat();
        }
      }

      // ── Тебя добавили в группу ───────────────────────────
      if (msg.type === 'group_member_added') {
        const name = msg.chat_name || 'Группа';
        toast.success(`Вас добавили в группу «${name}»`);
        // Обновляем список чатов чтобы новая группа появилась
        api('/chats/', 'GET').then(data => {
          if (data?.chats) store.setChats(data.chats);
        }).catch(() => {});
      }

      // ── Онлайн статус ────────────────────────────────────
      if (msg.type === 'contacts_online' && Array.isArray(msg.user_ids)) {
        const online = new Set(msg.user_ids.filter(Number.isSafeInteger));
        if (!online.size) return;
        store.setChats(store.chats.map(c =>
          c.type === 'direct' && online.has(c.other_user_id) ? { ...c, is_online: true } : c
        ));
      }
      if (msg.type === 'user_online') store.updateChatOnline(msg.user_id, true);
      if (msg.type === 'user_offline') store.updateChatOnline(msg.user_id, false);
    };

    ws.onerror = () => {};

    ws.onclose = () => {
      clearInterval(heartbeatTimer.current);
      if (useAppStore.getState().token) {
        reconnectTimer.current = setTimeout(connectWS, reconnectDelay.current);
        reconnectDelay.current = Math.min(reconnectDelay.current * 1.5, 30000);
      }
    };
  }

  useEffect(() => {
    if (token) connectWS();
    return () => wsClose();
  }, [token]);

  return { wsRef };
}
