import { create } from 'zustand';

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

  logout: () => {
    localStorage.removeItem('msng_token');
    localStorage.removeItem('msng_chat');
    set((state) => ({
      ...emptyChat,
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
      chats: state.chats.map((c) =>
        c.id === chat?.id ? { ...c, has_unread: false } : c
      ),
      ...(!isSame && { ...emptyChat, chatVersion: state.chatVersion + 1 }),
    }));
  },

  clearCurrentChat: () => get().setCurrentChat(null),

  // ── Chats ─────────────────────────────────────────────
  chats: [],
  setChats: (chats) => set(({ onlineIds, currentChat }) => ({
    currentChat: chats.find(c => c.id === currentChat?.id) || currentChat,
    chats: onlineIds === null ? chats : chats.map(c => c.type === 'direct'
      ? { ...c, is_online: onlineIds.has(c.other_user_id) } : c),
  })),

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

  updateChatLastMessage: (chatId, content, updatedAt = new Date().toISOString()) =>
    set((state) => ({
      chats: state.chats
        .map((c) =>
          c.id === chatId ? { ...c, last_message: content, updated_at: updatedAt } : c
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
        if (msg.id < before[0].id) loadedOlder = true;
        if (!old.has(msg.id) || (byId.has(msg.id) && old.get(msg.id) !== msg && !msg.replay)) {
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