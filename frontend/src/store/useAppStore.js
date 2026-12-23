import { create } from 'zustand';

// Проверяем только совпадение сессии между вкладками.
// Подлинность токена и права доступа проверяет сервер.
function sessionIdentity(token) {
  try {
    const payload = token.split('.')[1].replace(/-/g, '+').replace(/_/g, '/');
    const { sub, sid } = JSON.parse(atob(payload));
    return sub && sid ? JSON.stringify([sub, sid]) : null;
  } catch {
    return null;
  }
}

export function sameSession(previous, next) {
  const identity = sessionIdentity(previous);
  return Boolean(identity && identity === sessionIdentity(next));
}

const emptyChat = {
  messages: [], deletedIds: new Set(), nextCursor: null, hasMore: false,
  replyTo: null, pendingMedia: null, isUploading: false,
};

function hideDeletedQuote(msg, deletedIds) {
  return deletedIds.has(msg.reply_to?.id) ? { ...msg, reply_to: null } : msg;
}

const useAppStore = create((set, get) => ({
  // ── Auth ──────────────────────────────────────────────
  token: localStorage.getItem('msng_token'),
  me: null,
  isAdmin: false,
  sessionVersion: 0,
  chatVersion: 0,
  galleryVersion: 0,
  onlineIds: null,

  setToken: (token) => {
    localStorage.setItem('msng_token', token);
    set({ token });
  },

  setMe: (me) => set({ me, isAdmin: Boolean(me?.is_admin) }),
  setIsAdmin: (isAdmin) => set({ isAdmin }),

  syncSession: () => {
    const { token, logout } = get();
    if (!token) return;
    const saved = localStorage.getItem('msng_token');
    if (token === saved) return;
    if (sameSession(token, saved)) set({ token: saved });
    else logout();
  },

  logout: () => {
    const saved = localStorage.getItem('msng_token');
    if (!saved || saved === get().token || sameSession(saved, get().token)) {
      localStorage.removeItem('msng_token');
      localStorage.removeItem('msng_chat');
    }
    set((state) => ({
      ...emptyChat,
      drafts: {}, failedSends: {}, readThrough: {},
      sessionVersion: state.sessionVersion + 1,
      chatVersion: state.chatVersion + 1,
      token: null, me: null, isAdmin: false,
      currentChat: null, onlineIds: null, chats: [], contacts: [],
      lastInvite: null, customEmojis: [], inputRef: null,
    }));
  },

  // ── Current Active Chat ───────────────────────────────
  currentChat: null,

  setCurrentChat: (chat) => {
    if (chat) {
      localStorage.setItem("msng_chat", JSON.stringify({ id: chat.id, type: chat.type }));
    } else {
      localStorage.removeItem('msng_chat');
    }
    const prev = get().currentChat;
    const isSame = prev?.type === chat?.type && prev?.id === chat?.id;
    set((state) => ({
      currentChat: chat,
      ...(!isSame && { ...emptyChat, chatVersion: state.chatVersion + 1 }),
    }));
  },

  clearCurrentChat: () => get().setCurrentChat(null),

  // ── Chats ─────────────────────────────────────────────
  chats: [],
  readThrough: {},
  drafts: {},
  failedSends: {},

  // Черновики живут только в памяти текущей сессии.
  saveDraft: (id, text, session) => set(state => {
    if (session !== state.sessionVersion || !state.chats.some(c => c.id === id)) return state;
    const drafts = { ...state.drafts };
    if (text) drafts[id] = text;
    else delete drafts[id];
    return { drafts };
  }),

  queueFailed: (id, item, session) => set(state => {
    if (session !== state.sessionVersion || !state.chats.some(c => c.id === id)) return state;
    return { failedSends: {
      ...state.failedSends, [id]: [...(state.failedSends[id] || []), item],
    } };
  }),

  dismissFailed: id => set(state => {
    const failedSends = { ...state.failedSends };
    if (failedSends[id]?.length > 1) failedSends[id] = failedSends[id].slice(1);
    else delete failedSends[id];
    return { failedSends };
  }),

  setChats: (incoming) => set(state => {
    const ids = new Set(incoming.map(c => c.id));
    const retained = entries => Object.fromEntries(
      Object.entries(entries).filter(([id]) => ids.has(Number(id)))
    );
    const chats = incoming.map(c => {
      const chat = { ...c };
      if (c.type === 'direct' && state.onlineIds !== null) {
        chat.is_online = state.onlineIds.has(c.other_user_id);
      }
      if (chat.last_message_id === null ||
          chat.last_message_id <= state.readThrough[c.id]) chat.has_unread = false;
      return chat;
    });
    return {
      chats,
      drafts: retained(state.drafts),
      failedSends: retained(state.failedSends),
      readThrough: retained(state.readThrough),
      currentChat: chats.find(c => c.id === state.currentChat?.id) || state.currentChat,
    };
  }),

  markRead: (chatId, through) => set(state => {
    if (!through || through <= state.readThrough[chatId]) return state;
    return {
      readThrough: { ...state.readThrough, [chatId]: through },
      chats: state.chats.map(c => c.id === chatId && !(c.last_message_id > through)
        ? { ...c, has_unread: false } : c),
    };
  }),

  setOnlineContacts: (ids) => {
    const onlineIds = new Set(ids);
    set(({ chats }) => ({
      onlineIds,
      chats: chats.map(c => c.type === 'direct'
        ? { ...c, is_online: onlineIds.has(c.other_user_id) } : c),
    }));
  },

  setChatUnread: (chatId, value) =>
    set((state) => ({
      chats: state.chats.map((c) =>
        c.id === chatId ? { ...c, has_unread: value } : c
      ),
    })),

  updateChatOnline: (userId, isOnline) => {
    const ids = new Set(get().onlineIds);
    if (isOnline) ids.add(userId);
    else ids.delete(userId);
    get().setOnlineContacts(ids);
  },

  updateChatLastMessage: (chatId, content, updatedAt = new Date().toISOString(), id, senderId) =>
    set((state) => ({
      chats: state.chats
        .map((c) =>
          c.id === chatId && !(c.last_message_id > id)
            ? { ...c, last_message: content, updated_at: updatedAt, last_message_id: id, last_sender_id: senderId }
            : c
        )
        .sort((a, b) => new Date(b.updated_at) - new Date(a.updated_at)),
    })),

  // ── Contacts ──────────────────────────────────────────
  contacts: [],
  setContacts: (contacts) => set({ contacts }),

  // ── Messages ──────────────────────────────────────────
  messages: [],
  deletedIds: new Set(),
  nextCursor: null,
  hasMore: false,

  // Ответ истории может прийти после нового сообщения по WebSocket.
  mergeHistory: (version, messages, nextCursor) =>
    set((state) => {
      if (state.chatVersion !== version) return state;
      const byId = new Map(state.messages.map(m => [m.id, m]));
      for (const msg of messages) {
        if (state.deletedIds.has(msg.id)) continue;
        if (!byId.has(msg.id) || byId.get(msg.id).replay) {
          byId.set(msg.id, hideDeletedQuote(msg, state.deletedIds));
        }
      }
      return {
        messages: [...byId.values()].sort((a, b) => a.id - b.id),
        nextCursor,
        hasMore: nextCursor != null,
      };
    }),

  // После разрыва сверяем загруженный диапазон с сервером. Сохраняем
  // события, которые пришли по сокету уже во время синхронизации.
  syncHistory: (version, before, restored, cursor) =>
    set(state => {
      if (version !== state.chatVersion) return state;
      const old = new Map(before.map(m => [m.id, m]));
      const byId = new Map(restored.filter(m => !state.deletedIds.has(m.id))
        .map(m => [m.id, hideDeletedQuote(m, state.deletedIds)]));
      let loadedOlder = false;
      for (const msg of state.messages) {
        if (before.length && msg.id < before[0].id) loadedOlder = true;
        if ((!old.has(msg.id) && !msg.replay) || (byId.has(msg.id) && old.get(msg.id) !== msg && !msg.replay)) {
          byId.set(msg.id, msg);
        }
      }
      const nextCursor = loadedOlder ? state.nextCursor : cursor;
      return {
        messages: [...byId.values()].sort((a,b) => a.id - b.id),
        nextCursor, hasMore: nextCursor != null,
        galleryVersion: state.galleryVersion + 1,
        replyTo: byId.has(state.replyTo?.id) ? state.replyTo : null,
      };
    }),

  addMessage: (msg) =>
    set((state) => {
      if (state.deletedIds.has(msg.id) || state.messages.some((m) => m.id === msg.id)) return state;
      const messages = [...state.messages, hideDeletedQuote(msg, state.deletedIds)];
      if (messages.at(-2)?.id > msg.id) messages.sort((a, b) => a.id - b.id);
      return { messages, galleryVersion: state.galleryVersion + (msg.media_url ? 1 : 0) };
    }),

  removeMessage: (msgId) =>
    set((state) => {
      const deletedIds = new Set(state.deletedIds).add(msgId);
      return {
        deletedIds,
        galleryVersion: state.galleryVersion + 1,
        replyTo: state.replyTo?.id === msgId ? null : state.replyTo,
        messages: state.messages.filter(m => m.id !== msgId)
          .map(m => hideDeletedQuote(m, deletedIds)),
      };
    }),

  editMessage: (id, content) => set(state => ({
    messages: state.messages.map(m => {
      if (m.id === id) return { ...m, content };
      if (m.reply_to?.id === id) return { ...m, reply_to: { ...m.reply_to, content: content.slice(0, 120) } };
      return m;
    }),
    replyTo: state.replyTo?.id === id ? { ...state.replyTo, content } : state.replyTo,
  })),

  updateMessageReactions: (msgId, reactions) =>
    set((state) => ({
      messages: state.messages.map((m) =>
        m.id === msgId ? { ...m, reactions } : m
      ),
    })),

  // ── UI / Helpers ──────────────────────────────────────
  activeTab: 'all',
  setActiveTab: (activeTab) => set({ activeTab }),

  lastInvite: null,
  setLastInvite: (lastInvite) => set({ lastInvite }),

  replyTo: null,
  setReplyTo: (replyTo) => set(state => ({ replyTo: state.deletedIds.has(replyTo?.id) ? null : replyTo })),
  clearReplyTo: () => set({ replyTo: null }),

  // ── Custom Emojis ─────────────────────────────────────
  customEmojis: [],
  setCustomEmojis: (customEmojis) => set({ customEmojis }),

  // ── Input Ref ─────────────────────────────────────────
  inputRef: null,
  setInputRef: (inputRef) => set({ inputRef }),

  // ── Pending Media ─────────────────────────────────────
  pendingMedia: null,
  isUploading: false,
  setPendingMedia: (pendingMedia) => set({ pendingMedia }),
  setIsUploading: (isUploading) => set({ isUploading }),
  removePendingMedia: () => set({ pendingMedia: null, isUploading: false }),
}));

export default useAppStore;