import { useEffect, useRef } from 'react';
import { API_BASE } from '../config';
import { api } from '../services/api';
import useAppStore from '../store/useAppStore';
import { useNotifications } from './useNotifications';
import toast from 'react-hot-toast';

export function useWebSocket() {
  const wsRef = useRef(null);
  const reconnectTimer = useRef(null);
  const heartbeatTimer = useRef(null);
  const reconnectDelay = useRef(3000);

  const { notifyUser } = useNotifications();
  const token = useAppStore(s => s.token);

  function wsClose() {
    clearInterval(heartbeatTimer.current);
    clearTimeout(reconnectTimer.current);
    if (wsRef.current) {
      wsRef.current.onclose = null;
      wsRef.current.close();
      wsRef.current = null;
    }
  }

  const connected = useRef(false);

  useEffect(() => {
    let cancelled = false;
    let syncId = 0;
    let refreshId = 0;

    async function reloadChats() {
      try {
        const run = ++refreshId;
        const { chatVersion: opening, chats: before } = useAppStore.getState();
        const data = await api('/chats/');
        const state = useAppStore.getState();
        if (cancelled || run !== refreshId || !data?.chats || !state.token) return;
        // Пока загружался список, новое событие могло уже обновить превью.
        const prior = new Map(before.map(c => [c.id, c.last_message_id]));
        const live = new Map(state.chats.map(c => [c.id, c]));
        const chats = data.chats.map(c => {
          const current = live.get(c.id);
          if (!current || prior.get(c.id) === current.last_message_id ||
              !(current.last_message_id > (c.last_message_id ?? 0))) return c;
          return { ...c, last_message_id: current.last_message_id, last_sender_id: current.last_sender_id,
            last_message: current.last_message, updated_at: current.updated_at, has_unread: current.has_unread };
        });
        state.setChats(chats.sort((a, b) => new Date(b.updated_at) - new Date(a.updated_at)));
        if (opening === state.chatVersion && state.currentChat && !data.chats.some(c => c.id === state.currentChat.id)) {
          state.clearCurrentChat();
        }
      } catch { /* Попробуем снова при восстановлении соединения. */ }
    }

    async function restoreHistory() {
      const run = ++syncId;
      const state = useAppStore.getState();
      if (!state.currentChat) return;
      const oldest = state.messages[0]?.id;
      const path = '/chats/' + state.currentChat.id + '/messages';
      const restored = [];
      let cursor = null;
      do {
        const page = await api(cursor ? path + '?cursor=' + cursor : path + '?mark_read=false');
        if (cancelled || run !== syncId || state.chatVersion !== useAppStore.getState().chatVersion) return;
        restored.push(...page.messages);
        cursor = page.next_cursor;
      } while (cursor && oldest && cursor > oldest);
      state.syncHistory(state.chatVersion, state.messages, restored, cursor);
    }

    async function connectWS() {
      const stale = () => cancelled;
      if (stale()) return;
      wsClose();

      let ticket;
      try {
        const data = await api('/auth/ws/ticket', 'POST');
        ticket = data.ticket;
      } catch {
        if (!stale() && useAppStore.getState().token) {
          reconnectTimer.current = setTimeout(() => connectWS(), reconnectDelay.current);
          reconnectDelay.current = Math.min(reconnectDelay.current * 1.5, 30000);
        }
        return;
      }

      if (stale() || !useAppStore.getState().token) return;
      const wsBase = API_BASE().replace(/^http/, 'ws');
      const ws = new WebSocket(`${wsBase}/ws?ticket=${ticket}`);
      wsRef.current = ws;

      ws.onopen = () => {
        if (stale() || wsRef.current !== ws) return;
        useAppStore.getState().setOnlineContacts([]);
        if (connected.current) {
          reloadChats();
          restoreHistory().catch(() => {});
        }
        connected.current = true;
        reconnectDelay.current = 3000;
        heartbeatTimer.current = setInterval(() => {
          if (ws.readyState === WebSocket.OPEN) ws.send('ping');
        }, 20000);
      };

      ws.onmessage = ({ data }) => {
        let msg;
        try {
          msg = JSON.parse(data);
        } catch {
          return;
        }

        if (stale() || wsRef.current !== ws) return;
        const store = useAppStore.getState();
        const chat = store.currentChat;
        const myId = store.me?.id;

        if (msg.type === 'resync_required') {
          reloadChats();
          restoreHistory().catch(() => {});
          return;
        }
        if (msg.type === 'chat_read') {
          store.markRead(msg.chat_id, msg.message_id);
          return;
        }

        // Сервер использует new_message и для диалогов, и для групп.
        if (msg.type === 'new_message' || msg.type === 'new_group_message') {
          const chatId = msg.chat_id;
          const target = store.chats.find(c => c.id === chatId);
          if (chat?.id === chatId && store.deletedIds.has(msg.id)) return;
          const newer = !(target?.last_message_id >= msg.id);
          if (chat?.id === chatId) {
            store.addMessage({ ...msg, content: msg.content || '', reactions: msg.reactions || [] });
          } else if (newer && msg.sender_id !== myId && !msg.replay &&
                     !(store.readThrough[chatId] >= msg.id)) {
            store.setChatUnread(chatId, true);
            if (localStorage.getItem('notifications:' + myId) !== 'off' &&
                localStorage.getItem('muted:' + myId + ':' + chatId) !== 'yes') {
              notifyUser(target?.name || 'Новое сообщение', msg.content || '');
            }
          }
          if (!msg.replay && newer) {
            store.updateChatLastMessage(chatId, msg.content || 'Файл', msg.created_at, msg.id, msg.sender_id);
          }
          if (!target && !msg.replay) reloadChats();
        }

        // ── Реакции ──────────────────────────────────────────
        if (msg.type === 'reaction_update' || msg.type === 'group_reaction_update') {
          if (msg.chat_id === chat?.id) store.updateMessageReactions(msg.message_id, msg.reactions);
        }

        // ── Удаление сообщения ───────────────────────────────
        if (msg.type === 'message_deleted' || msg.type === 'group_message_deleted') {
          if (msg.chat_id === chat?.id) store.removeMessage(msg.message_id);
          reloadChats();
        }

        if (msg.type === 'message_edited') {
          if (msg.chat_id === chat?.id) store.editMessage(msg.message_id, msg.content);
          reloadChats();
        }

        if (msg.type === 'profile_updated' || msg.type === 'chat_updated') {
          reloadChats();
        }

        // ── Удаление группы (для всех участников) ────────────
        if (msg.type === 'chat_deleted') {
          const targetChat = store.chats.find(c => c.id === msg.chat_id);
          if (targetChat?.type === 'group') {
            toast(`Группа «${targetChat.name}» удалена`);
          }
          refreshId++;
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
          refreshId++;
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
          reloadChats();
        }

        // ── Онлайн статус ────────────────────────────────────
        if (msg.type === 'contacts_online') store.setOnlineContacts(msg.user_ids || []);
        if (msg.type === 'user_online') store.updateChatOnline(msg.user_id, true);
        if (msg.type === 'user_offline') store.updateChatOnline(msg.user_id, false);
      };

      ws.onerror = () => {};

      ws.onclose = () => {
        if (stale() || wsRef.current !== ws) return;
        syncId++;
        clearInterval(heartbeatTimer.current);
        if (useAppStore.getState().token) {
          reconnectTimer.current = setTimeout(() => connectWS(), reconnectDelay.current);
          reconnectDelay.current = Math.min(reconnectDelay.current * 1.5, 30000);
        }
      };
    }

    if (token) connectWS();
    return () => { cancelled = true; wsClose(); };
  }, [token, notifyUser]);

  return { wsRef };
}
