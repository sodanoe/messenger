import { emptyChat } from './emptyChat';
import { draftStorage } from '../utils/draftStorage';

export const timelineIncoming = chat => chat && ('last_timeline_incoming_id' in chat ? chat.last_timeline_incoming_id ?? 0 : chat.last_incoming_id ?? chat.last_message_id ?? 0);

export const chatSlice = (set, get) => ({
  // ── Current Active Chat ───────────────────────────────
  currentChat: null,
  openedUnreadToken: null,
  tailRequest: 0,
  messageJump: null,
  jumpNonce: 0,
  requestMessageJump: (chatId, messageId, threadRootId = null) => set(state => ({
    jumpNonce: state.jumpNonce + 1,
    messageJump: {chatId, messageId, threadRootId, nonce: state.jumpNonce + 1},
  })),
  clearMessageJump: nonce => set(state => state.messageJump?.nonce === nonce ? {messageJump:null} : state),

  setCurrentChat: (chat) => {
    if (chat && !chat.draft) {
      localStorage.setItem("msng_chat", JSON.stringify({ id: chat.id, type: chat.type }));
    } else {
      localStorage.removeItem('msng_chat');
    }
    const prev = get().currentChat;
    const isSame = prev?.type === chat?.type && prev?.id === chat?.id;
    set((state) => ({
      currentChat: chat,
      tailRequest: state.tailRequest + 1,
      ...(!isSame && { ...emptyChat, chatVersion: state.chatVersion + 1 }),
      openedUnreadToken: chat?.manual_unread_token ?? null,
    }));
  },

  clearCurrentChat: () => get().setCurrentChat(null),

  // ── Chats ─────────────────────────────────────────────
  chats: [],
  readThrough: {},

  setChats: (incoming, presenceAtStart = undefined) => set(state => {
    const readThrough = { ...state.readThrough };
    const previous = new Map(state.chats.map(c => [c.id, c]));
    const onlineIds = new Set(state.onlineIds);
    const presenceChanged = presenceAtStart !== undefined && presenceAtStart !== state.onlineIds;
    const ids = new Set(incoming.map(c => c.id));
    if (state.me?.id) draftStorage.prune(state.me.id,ids);
    const retained = (entries, allowDraft = false) => Object.fromEntries(
      Object.entries(entries).filter(([id]) => ids.has(Number(id)) || (allowDraft && Number(id) < 0))
    );
    const chats = incoming.map(c => {
      const chat = { ...c };
      if (typeof c.timeline_has_unread === "boolean") chat.has_unread = c.timeline_has_unread;
      delete chat.timeline_has_unread;
      if (c.type === 'direct') {
        if (chat.peer_active === false) {
          chat.is_online = false;
          chat.last_seen_at = null;
          onlineIds.delete(c.other_user_id);
        } else if (presenceChanged) chat.is_online = onlineIds.has(c.other_user_id);
        else if (c.is_online) onlineIds.add(c.other_user_id);
        else onlineIds.delete(c.other_user_id);
        if ('peer_read_through' in c) {
          chat.peer_read_through = Math.max(c.peer_read_through || 0, previous.get(c.id)?.peer_read_through || 0);
        }
      }
      if (c.read_through) readThrough[c.id] = Math.max(c.read_through, readThrough[c.id] || 0);
      if (chat.manual_unread_token) chat.has_unread = true;
      else if (chat.last_message_id === null ||
          timelineIncoming(chat) <= readThrough[c.id]) chat.has_unread = false;
      return chat;
    });
    return {
      chats, chatsLoaded:true,
      drafts: retained(state.drafts, true),
      richDrafts:retained(state.richDrafts,true),
      threadDrafts: Object.fromEntries(Object.entries(state.threadDrafts).filter(([key]) => ids.has(Number(key.split(':')[0])))),
      richThreadDrafts:Object.fromEntries(Object.entries(state.richThreadDrafts).filter(([key])=>ids.has(Number(key.split(':')[0])))),
      retries: retained(state.retries, true),
      failedSends: retained(state.failedSends, true),
      onlineIds,
      readThrough: retained(readThrough),
      currentChat: chats.find(c => c.id === state.currentChat?.id) || state.currentChat,
    };
  }),

  setChatNotificationMuted: (id,notifications_muted) => set(state => {
    const update = chat => chat?.id === id && chat.notifications_muted !== notifications_muted ? {...chat,notifications_muted} : chat;
    return {chats:state.chats.map(update),currentChat:update(state.currentChat)};
  }),

  completeDirectDraft: (draft, result, chatVersion, sessionVersion, mediaId) => {
    const state = get();
    if (state.sessionVersion !== sessionVersion) return;
    const existing = state.chats.find(chat => chat.id === result.chat_id);
    const chat = existing ?? {
      id: result.chat_id, type: 'direct', other_user_id: draft.other_user_id,
      name: draft.name, avatar_url: draft.avatar_url, hidden: false, contact_status: 'accepted',
      is_online: false, has_unread: false, read_through: null, last_incoming_id: null, last_timeline_incoming_id: null,
      last_message: result.content || '', last_message_id: result.id,
      last_sender_id: result.sender_id, last_msg_media_id: mediaId,
      last_msg_file_name: result.attachment?.name ?? null, updated_at: result.created_at,
    };
    if (!existing) state.setChats([chat, ...state.chats]);
    if (state.chatVersion === chatVersion && state.currentChat?.id === draft.id) {
      state.setCurrentChat(chat);
    }
  },

  recordPeerRead: (chatId, through) => set(state => ({
    chats: state.chats.map(c => c.id === chatId && c.type === 'direct'
      ? { ...c, peer_read_through: Math.max(c.peer_read_through || 0, through) } : c),
  })),

  markRead: (chatId, through, clearedToken = null) => set(state => {
    if (!through) return state;
    const chat = state.chats.find(c => c.id === chatId);
    const clearMarker = Boolean(clearedToken && chat?.manual_unread_token === clearedToken);
    const previous = state.readThrough[chatId] || 0;
    if (through <= previous && !clearMarker) return state;
    const position = Math.max(through, previous);
    const update = c => {
      if (c?.id !== chatId) return c;
      const marker = clearMarker ? null : c.manual_unread_token;
      return { ...c, manual_unread_token: marker,
        has_unread: Boolean(marker || timelineIncoming(c) > position) };
    };
    return {
      readThrough: { ...state.readThrough, [chatId]: position },
      chats: state.chats.map(update),
      currentChat: clearMarker ? update(state.currentChat) : state.currentChat,
      openedUnreadToken: clearMarker && state.openedUnreadToken === clearedToken ? null : state.openedUnreadToken,
    };
  }),

  setOnlineContacts: (ids) => {
    const onlineIds = new Set(ids);
    set(({ chats }) => ({
      onlineIds,
      chats: chats.map(c => c.type === 'direct'
        ? { ...c, is_online: c.peer_active !== false && onlineIds.has(c.other_user_id), ...(c.peer_active === false || onlineIds.has(c.other_user_id) ? {last_seen_at:null} : {}) } : c),
    }));
  },

  setManualUnreadToken: (chatId, marker, previousMarker) => set(state => {
    const current = state.chats.find(c => c.id === chatId);
    if (!current || (current.manual_unread_token ?? null) !== previousMarker && current.manual_unread_token !== marker) return state;
    const update = c => c?.id === chatId
      ? { ...c, manual_unread_token: marker, has_unread: Boolean(marker || timelineIncoming(c) > (state.readThrough[chatId] || 0)) }
      : c;
    return { chats: state.chats.map(update), currentChat: update(state.currentChat) };
  }),

  setChatUnread: (chatId, value) =>
    set((state) => ({
      chats: state.chats.map((c) =>
        c.id === chatId ? { ...c, has_unread: value } : c
      ),
    })),

  clearLastSeen: userId => set(state => ({
    chats: state.chats.map(c => c.type === 'direct' && c.other_user_id === userId ? {...c, last_seen_at:null} : c),
    currentChat: state.currentChat?.type === 'direct' && state.currentChat.other_user_id === userId
      ? {...state.currentChat, last_seen_at:null} : state.currentChat,
  })),

  updateChatOnline: (userId, isOnline) => {
    const ids = new Set(get().onlineIds);
    if (isOnline) ids.add(userId);
    else ids.delete(userId);
    get().setOnlineContacts(ids);
  },

  updateChatLastMessage: (chatId, content, updatedAt = new Date().toISOString(), id, senderId, threadRootId = null) =>
    set((state) => ({
      chats: state.chats
        .map((c) =>
          c.id === chatId
            ? { ...c,
                ...(c.last_message_id > id ? {} : { last_message: content, updated_at: updatedAt, last_message_id: id,
                  last_msg_media_id: null, last_msg_file_name: null, last_sender_id: senderId }),
                last_incoming_id: senderId !== state.me?.id ? Math.max(c.last_incoming_id || 0, id) : c.last_incoming_id,
                ...('last_timeline_incoming_id' in c && senderId !== state.me?.id && threadRootId == null
                  ? {last_timeline_incoming_id: Math.max(c.last_timeline_incoming_id || 0, id)} : {}) }
            : c
        )
        .sort((a, b) => new Date(b.updated_at) - new Date(a.updated_at)),
    })),

});
