import { api } from './api';
import useAppStore from '../store/useAppStore';
import { accountPreferenceKey, chatPreferenceKey, legacyAccountLevel, legacyChatMuted } from '../utils/notificationPreferences';

const latest = new Map(), migrationRetry = new Map();
function removeLegacy(key) { try { localStorage.removeItem(key); } catch { /* server setting remains authoritative */ } }

async function change(path,key,body,apply) {
  const {me,sessionVersion} = useAppStore.getState();
  if (!me?.id) return;
  const request = Symbol(key);
  latest.set(key,request);
  try {
    const data = await api(path,'PATCH',body);
    const live = useAppStore.getState();
    if (live.sessionVersion !== sessionVersion || live.me?.id !== me.id || latest.get(key) !== request) return;
    apply(live,data);
    removeLegacy(key);
    return data;
  } finally { if (latest.get(key) === request) latest.delete(key); }
}

export function setAccountNotifications(level,ifUnset = false) {
  const {me} = useAppStore.getState();
  return change('/users/me/notifications',accountPreferenceKey(me?.id),{level,if_unset:ifUnset},
    (state,data) => state.setNotificationLevel(data.notification_level));
}

async function changeDnd(path,prefix,body,apply) {
  const {me,sessionVersion} = useAppStore.getState();
  if (!me?.id) return;
  const key = `${prefix}:${me.id}`;
  const request = Symbol(key);
  latest.set(key,request);
  try {
    const data = await api(path,'PATCH',body);
    const live = useAppStore.getState();
    if (live.sessionVersion !== sessionVersion || live.me?.id !== me.id || latest.get(key) !== request) return;
    apply(live,data);
    return data;
  } finally { if (latest.get(key) === request) latest.delete(key); }
}

export function setTemporaryDnd(minutes) {
  return changeDnd('/users/me/dnd','temporary-dnd',{minutes},(state,data)=>state.setDndPreference(data));
}

export function setScheduledDnd(schedule) {
  return changeDnd('/users/me/dnd/schedule','scheduled-dnd',{schedule},(state,data)=>state.setScheduledDndPreference(data));
}

export function setChatNotifications(chatId,muted,ifUnset = false) {
  const {me} = useAppStore.getState();
  return change(`/chats/${chatId}/notifications`,chatPreferenceKey(me?.id,chatId),{muted,if_unset:ifUnset},
    (state,data) => state.setChatNotificationMuted(chatId,data.notifications_muted));
}

// Import only explicit legacy settings so ordinary users need no writes. The
// backend's atomic if_unset protects a newer choice from another device.
// Limit the number of simultaneous migrations; periodic list refresh retries
// any transient failures, without overriding an explicit server preference.
export function migrateLegacyNotifications(me,chats) {
  if (!me?.id || !Object.hasOwn(me,'notification_level')) return;
  const now = Date.now();
  const jobs = [];
  const global = legacyAccountLevel(me.id);
  if (global != null) {
    const key = accountPreferenceKey(me.id);
    if (me.notification_level == null) jobs.push([key,() => setAccountNotifications(global,true)]);
    else removeLegacy(key);
  }
  for (const chat of chats) {
    if (!Object.hasOwn(chat,'notifications_muted')) continue;
    const muted = legacyChatMuted(me.id,chat.id);
    if (muted == null) continue;
    const key = chatPreferenceKey(me.id,chat.id);
    if (chat.notifications_muted == null) jobs.push([key,() => setChatNotifications(chat.id,muted,true)]);
    else removeLegacy(key);
  }
  for (const [key,run] of jobs.filter(([key]) => !latest.has(key) && (migrationRetry.get(key) || 0) <= now).slice(0,Math.max(0,4-latest.size))) {
    migrationRetry.set(key,now + 30000);
    run().then(data => { if (data) migrationRetry.delete(key); }).catch(() => {});
  }
}
