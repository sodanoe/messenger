import { emptyChat } from './emptyChat';

export const chatSlice = (set, get) => ({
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
      retries: retained(state.retries),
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
});
