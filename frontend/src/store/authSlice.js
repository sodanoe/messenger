import { emptyChat } from './emptyChat';
import { draftStorage } from '../utils/draftStorage';
import { dndClockOffset, sameDndSchedule } from '../utils/notificationPreferences';

// Проверяем только совпадение сессии между вкладками.
// Подлинность токена и права доступа проверяет сервер.
export function sessionIdentity(token) {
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
  adminWorkspaceOpen: false,
  setAdminWorkspaceOpen: open => set(state => ({adminWorkspaceOpen: Boolean(open && state.isAdmin)})),
  sessionVersion: 0,
  authAttemptVersion:0,
  invalidateAuthAttempt:()=>set(state=>({authAttemptVersion:state.authAttemptVersion+1})),
  chatVersion: 0,
  galleryVersion: 0,
  filesVersion: 0,
  mentionRevision: 0,
  threadInboxRevision: 0,
  savedInboxRevision: 0,
  pinRevision: 0,
  contactRevision: 0,
  membershipRevision: 0,
  notificationRevision: 0,
  dndRevision: 0,
  dndScheduleRevision: 0,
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
    set(state=>({token,authAttemptVersion:state.authAttemptVersion+1}));
  },

  setMe: (me) => set(state => {
    // A profile response from a tab whose session was replaced cannot claim
    // the local draft namespace of the newly signed-in account.
    const saved = localStorage.getItem('msng_token');
    if (me?.id && (!saved || saved !== state.token && !sameSession(saved,state.token))) return state;
    const sameAccountId = Boolean(me?.id && me.id === state.me?.id);
    const normalized = me?.id && Object.hasOwn(me,'dnd_until') ? {
      ...me,
      dnd_clock_offset_ms: sameAccountId && me.dnd_server_time === state.me?.dnd_server_time
        ? (state.me?.dnd_clock_offset_ms ?? 0) : dndClockOffset(me.dnd_server_time),
    } : me;
    const profile = {me:normalized,isAdmin:Boolean(me?.is_admin),
      adminWorkspaceOpen:Boolean(me?.is_admin && me.id === state.me?.id && state.adminWorkspaceOpen),
      ...(me?.id === state.me?.id && me?.notification_level !== state.me?.notification_level ?
        {notificationRevision:state.notificationRevision+1} : {}),
      ...(sameAccountId && me?.dnd_until !== state.me?.dnd_until ? {dndRevision:state.dndRevision+1} : {}),
      ...(sameAccountId && !sameDndSchedule(me?.dnd_schedule,state.me?.dnd_schedule) ?
        {dndScheduleRevision:state.dndScheduleRevision+1} : {}),
    };
    if (!me?.id || me.id === state.me?.id) return profile;
    const stored = draftStorage.open(me.id);
    // The chat list can finish loading before the verified profile.
    const ids = new Set(state.chats.map(chat => chat.id));
    const allowed = id => !state.chatsLoaded || ids.has(Number(id));
    if (state.chatsLoaded) draftStorage.prune(me.id,ids);
    const sameAccount = !state.me?.id;
    const drafts = Object.fromEntries(Object.entries({...stored.drafts,...(sameAccount ? state.drafts : {})})
      .filter(([id]) => Number(id) < 0 || allowed(id)));
    const threadDrafts = Object.fromEntries(Object.entries({...stored.threadDrafts,...(sameAccount ? state.threadDrafts : {})})
      .filter(([key]) => allowed(key.split(':')[0])));
    const richDrafts=Object.fromEntries(Object.entries({...stored.richDrafts,...(sameAccount?state.richDrafts:{})})
      .filter(([id])=>Number(id)<0||allowed(id)));
    const richThreadDrafts=Object.fromEntries(Object.entries({...stored.richThreadDrafts,...(sameAccount?state.richThreadDrafts:{})})
      .filter(([key])=>allowed(key.split(':')[0])));
    // Text entered while the profile request was in flight is now verified.
    if (sameAccount) {
      for (const [id,text] of Object.entries(state.drafts)) if (id in drafts) draftStorage.write(me.id,'chat',id,text);
      for (const [key,value] of Object.entries(state.threadDrafts)) if (key in threadDrafts && value.content != null) draftStorage.write(me.id,'thread',key,value.content);
      for(const [id,value] of Object.entries(state.richDrafts))if(id in richDrafts&&value.format==='rich-v1')draftStorage.writeRich(me.id,'chat',id,value);
      for(const [key,value] of Object.entries(state.richThreadDrafts))if(key in richThreadDrafts&&value.format==='rich-v1')draftStorage.writeRich(me.id,'thread',key,value);
    }
    return {...profile,drafts,threadDrafts,richDrafts,richThreadDrafts};
  }),
  setIsAdmin: (isAdmin) => set(state => ({isAdmin, adminWorkspaceOpen: Boolean(isAdmin && state.adminWorkspaceOpen)})),
  setNotificationLevel: notification_level => set(state => state.me && state.me.notification_level !== notification_level ? {
    me:{...state.me,notification_level}, notificationRevision:state.notificationRevision+1,
  } : state),

  setDndPreference: data => set(state => state.me ? {
    me:{...state.me,dnd_until:data.dnd_until,dnd_server_time:data.dnd_server_time,
      dnd_clock_offset_ms:dndClockOffset(data.dnd_server_time)},
    dndRevision:state.dndRevision + (state.me.dnd_until === data.dnd_until ? 0 : 1),
  } : state),

  setScheduledDndPreference: data => set(state => state.me ? {
    me:{...state.me,dnd_schedule:data.dnd_schedule,dnd_server_time:data.dnd_server_time,
      dnd_clock_offset_ms:dndClockOffset(data.dnd_server_time)},
    dndScheduleRevision:state.dndScheduleRevision + (sameDndSchedule(state.me.dnd_schedule,data.dnd_schedule) ? 0 : 1),
  } : state),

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
    const {me,token} = get();
    if (me?.id) draftStorage.purge(me.id);
    if (!saved || saved === token || sameSession(saved, token)) {
      if (!me?.id) draftStorage.purgeStored();
      localStorage.removeItem('msng_token');
      localStorage.removeItem('msng_chat');
    }
    set((state) => ({
      ...emptyChat,
      drafts: {}, richDrafts:{},richThreadDrafts:{}, failedSends: {}, retries: {}, directDraftSends: {}, composerOperations: 0, readThrough: {}, threadDrafts: {},
      sessionVersion: state.sessionVersion + 1,
      authAttemptVersion:state.authAttemptVersion+1,
      chatVersion: state.chatVersion + 1,
      token: null, me: null, isAdmin: false, adminWorkspaceOpen: false, filesVersion: 0, mentionRevision: 0, threadInboxRevision: 0, savedInboxRevision: 0, pinRevision: 0, contactRevision: 0, membershipRevision: 0, notificationRevision:0, dndRevision:0, dndScheduleRevision:0,
      currentChat: null, onlineIds: null, chats: [], chatsLoaded:false,
      customEmojis: [], inputRef: null,
    }));
  },
});
