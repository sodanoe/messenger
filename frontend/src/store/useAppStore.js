import { create } from 'zustand';

const emptyChat = {
  messages: [], msgStore: {}, nextCursor: null, hasMore: false,
  replyTo: null, pendingMedia: null, isUploading: false,
};

const useAppStore = create((set, get) => ({
  // ── Auth ──────────────────────────────────────────────
  token: localStorage.getItem('msng_token'),
  me: null,
  isAdmin: false,
  sessionVersion: 0,
  chatVersion: 0,
  onlineIds: null,

  setToken: (token) => {
    localStorage.setItem('msng_token', token);
    set({ token });
  },

  setMe: (me) => set({ me }),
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
      localStorage.setItem('msng_chat', JSON.stringify(chat));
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
  setChats: (chats) => set(({ onlineIds }) => ({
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
  nextCursor: null,
  hasMore: false,

  // Ответ истории может прийти после нового сообщения по WebSocket.
  mergeHistory: (version, messages, nextCursor) =>
    set((state) => {
      if (state.chatVersion !== version) return state;
      const byId = new Map(state.messages.map(m => [m.id, m]));
      for (const msg of messages) {
        if (!byId.has(msg.id)) byId.set(msg.id, msg);
      }
      return {
        messages: [...byId.values()].sort((a, b) => a.id - b.id),
        nextCursor,
        hasMore: nextCursor != null,
      };
    }),

  addMessage: (msg) =>
    set((state) => {
      if (msg.id && state.messages.some((m) => m.id === msg.id)) return state;
      return { messages: [...state.messages, msg] };
    }),

  removeMessage: (msgId) =>
    set((state) => ({
      messages: state.messages.filter((m) => m.id !== msgId),
    })),

  updateMessageReactions: (msgId, reactions) =>
    set((state) => ({
      messages: state.messages.map((m) =>
        m.id === msgId ? { ...m, reactions } : m
      ),
    })),

  // ── UI / Helpers ──────────────────────────────────────
  msgStore: {},
  addToMsgStore: (id, data) =>
    set((state) => ({
      msgStore: { ...state.msgStore, [id]: data },
    })),

  activeTab: 'all',
  setActiveTab: (activeTab) => set({ activeTab }),

  lastInvite: null,
  setLastInvite: (lastInvite) => set({ lastInvite }),

  replyTo: null,
  setReplyTo: (replyTo) => set({ replyTo }),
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