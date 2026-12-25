import { emptyChat } from './emptyChat';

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

export const authSlice = (set, get) => ({
  // ── Auth ──────────────────────────────────────────────
  token: localStorage.getItem('msng_token'),
  me: null,
  isAdmin: false,
  sessionVersion: 0,
  chatVersion: 0,
  galleryVersion: 0,
  filesVersion: 0,
  mentionRevision: 0,
  threadInboxRevision: 0,
  savedInboxRevision: 0,
  pinRevision: 0,
  contactRevision: 0,
  membershipRevision: 0,
  refreshMembers: () => set(state => ({membershipRevision: state.membershipRevision + 1})),
  refreshContacts: () => set(state => ({contactRevision: state.contactRevision + 1})),
  refreshMentions: () => set(state => ({mentionRevision: state.mentionRevision + 1})),
  refreshThreadInbox: () => set(state => ({threadInboxRevision: state.threadInboxRevision + 1})),
  refreshSavedInbox: () => set(state => ({savedInboxRevision: state.savedInboxRevision + 1})),
  refreshPins: () => set(state => ({pinRevision: state.pinRevision + 1})),
  refreshFiles: () => set(state => ({filesVersion: state.filesVersion + 1})),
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
      drafts: {}, failedSends: {}, retries: {}, directDraftSends: {}, composerOperations: 0, readThrough: {}, threadDrafts: {},
      sessionVersion: state.sessionVersion + 1,
      chatVersion: state.chatVersion + 1,
      token: null, me: null, isAdmin: false, filesVersion: 0, mentionRevision: 0, threadInboxRevision: 0, savedInboxRevision: 0, pinRevision: 0, contactRevision: 0, membershipRevision: 0,
      currentChat: null, onlineIds: null, chats: [],
      lastInvite: null, customEmojis: [], inputRef: null,
    }));
  },
});
