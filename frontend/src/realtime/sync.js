import { api } from '../services/api';
import { getTimeline } from '../services/messages';
import useAppStore from '../store/useAppStore';
import { FONT_SIZES } from '../utils/appearance';

const fetchPage = path => api(path, 'GET', null, true, AbortSignal.timeout(20000));

export function createSync() {
  let cancelled = false;
  let syncId = 0;
  let refreshId = 0;
  let notificationId = 0;
  let dndId = 0;
  let appearanceId = 0;
  let retryTimer;
  let delay = 2000;

  function retry() {
    if (cancelled || retryTimer) return;
    retryTimer = setTimeout(refresh, delay);
    delay = Math.min(30000, delay * 2);
  }

  async function reloadChats() {
    try {
      const run = ++refreshId;
      const { chatVersion: opening, chats: before, onlineIds } = useAppStore.getState();
      const data = await fetchPage('/chats/');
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
          last_incoming_id: current.last_incoming_id, last_message: current.last_message, updated_at: current.updated_at, has_unread: current.has_unread,
          ...("last_timeline_incoming_id" in current ? { last_timeline_incoming_id: current.last_timeline_incoming_id, timeline_has_unread: current.has_unread } : {}) };
      });
      state.setChats(chats.sort((a, b) => new Date(b.updated_at) - new Date(a.updated_at)), onlineIds);
      const current = chats.find(c => c.id === state.currentChat?.id);
      if (opening === state.chatVersion && state.currentChat && !state.currentChat.draft && (!current || current.hidden)) {
        state.clearCurrentChat();
      }
    } catch { retry(); }
  }

  async function reloadDnd() {
    const {me,sessionVersion,dndRevision,dndScheduleRevision} = useAppStore.getState();
    // Old API profiles don't advertise DND. Do not query their missing route.
    if (!me?.id || !Object.hasOwn(me,'dnd_until')) return;
    const run = ++dndId;
    try {
      const data = await fetchPage('/users/me/dnd');
      const live = useAppStore.getState();
      if (cancelled || run !== dndId || live.sessionVersion !== sessionVersion || live.me?.id !== me.id) return;
      if (live.dndRevision === dndRevision) live.setDndPreference(data);
      if (Object.hasOwn(data,'dnd_schedule') && live.dndScheduleRevision === dndScheduleRevision)
        live.setScheduledDndPreference(data);
    } catch { /* periodic sync or realtime hint will retry */ }
  }

  async function reloadAppearancePreference(retry = true) {
    const {me,sessionVersion}=useAppStore.getState();
    if (!me?.id || !Object.hasOwn(me,'font_size')) return;
    const run=++appearanceId;
    try {
      const data=await fetchPage('/users/me/appearance');
      const live=useAppStore.getState();
      if (cancelled || run!==appearanceId || live.sessionVersion!==sessionVersion
          || live.me?.id!==me.id || !Object.hasOwn(FONT_SIZES,data?.font_size)) return;
      if (live.me.font_size!==me.font_size) {
        if(retry)reloadAppearancePreference(false);
        return;
      }
      live.setMe({...live.me,font_size:data.font_size});
    } catch { /* reconnect or a realtime hint will retry */ }
  }

  async function reloadNotificationPreferences() {
    reloadDnd();
    const {me,sessionVersion,notificationRevision} = useAppStore.getState();
    if (!me?.id || !Object.hasOwn(me,'notification_level')) return;
    const run = ++notificationId;
    try {
      const data = await fetchPage('/users/me/notifications');
      const live = useAppStore.getState();
      if (!cancelled && run === notificationId && live.sessionVersion === sessionVersion &&
          live.me?.id === me.id && live.notificationRevision === notificationRevision) live.setNotificationLevel(data.notification_level);
    } catch { /* periodic sync or realtime hint will retry */ }
  }

  async function restoreHistory() {
    const run = ++syncId;
    const state = useAppStore.getState();
    if (!state.currentChat || state.currentChat.draft) return;
    const { chatVersion, currentChat, messages, syncCursor } = state;
    const path = '/chats/' + currentChat.id;
    const obsolete = () => cancelled || run !== syncId ||
      chatVersion !== useAppStore.getState().chatVersion;

    async function snapshot() {
      const oldest = messages[0]?.id;
      const restored = [];
      let cursor = null;
      let checkpoint = null;
      do {
        const page = await getTimeline(currentChat.id,cursor,AbortSignal.timeout(20000));
        if (obsolete()) return;
        if (cursor == null) checkpoint = page.sync_cursor ?? null;
        restored.push(...page.messages);
        cursor = page.next_cursor;
      } while (cursor && oldest && cursor > oldest);
      state.syncHistory(chatVersion, messages, restored, cursor, checkpoint);
    }

    try {
      if (syncCursor == null) {
        await snapshot();
      } else {
        // Fix an upper bound so incoming traffic cannot keep this loop open.
        let after = syncCursor;
        let through;
        for (;;) {
          const suffix = through == null ? '' : '&through=' + through;
          const page = await fetchPage(path + '/changes?after=' + after + suffix);
          if (obsolete()) return;
          if (page.has_more && page.sync_cursor <= after) throw Error('Invalid sync cursor');
          state.applyChanges(chatVersion, after, page);
          if (!page.has_more) break;
          after = page.sync_cursor;
          through = page.through;
        }
      }
      // applyChanges/syncHistory invalidate threads only when actual data changes.
      delay = 2000;
    } catch (error) {
      if (obsolete()) return;
      if ([403, 404].includes(error.status)) {
        state.clearCurrentChat();
        reloadChats();
      } else if (error.status === 409) {
        await snapshot().catch(retry);
      } else {
        retry();
      }
    }
  }

  function refresh() {
    if (cancelled) return;
    clearTimeout(retryTimer);
    retryTimer = null;
    useAppStore.getState().refreshMentions();
    useAppStore.getState().refreshThreadInbox();
    useAppStore.getState().refreshSavedInbox();
    useAppStore.getState().refreshPins();
    useAppStore.getState().refreshFiles();
    useAppStore.getState().refreshContacts();
    reloadChats();
    reloadNotificationPreferences();
    reloadAppearancePreference();
    restoreHistory();
  }

  function pause() {
    syncId++;
    refreshId++;
    notificationId++;
    dndId++;
    appearanceId++;
    clearTimeout(retryTimer);
    retryTimer = null;
  }

  return {
    refresh, reloadChats, reloadNotificationPreferences, reloadAppearancePreference, restoreHistory, pause,
    invalidateList: () => { refreshId++; },
    close() { cancelled = true; pause(); },
  };
}
