// A null server value signals an account/chat not configured yet. Only then
// may a legacy device setting be used and conditionally migrated.
export const accountPreferenceKey = id => `notifications:${id}`;
export const chatPreferenceKey = (id,chatId) => `muted:${id}:${chatId}`;

function read(key,storage) {
  try { return (storage ?? globalThis.localStorage)?.getItem(key) ?? null; }
  catch { return null; }
}

export function legacyAccountLevel(id,storage) {
  const value = read(accountPreferenceKey(id),storage);
  return value === 'off' ? 'off' : value === 'on' ? 'all' : null;
}

export function legacyChatMuted(id,chatId,storage) {
  const value = read(chatPreferenceKey(id,chatId),storage);
  return value === 'yes' ? true : value === 'no' ? false : null;
}

export function notificationLevel(me,storage) {
  if (!me?.id) return 'off';
  return me.notification_level ?? legacyAccountLevel(me.id,storage) ?? 'all';
}

export function chatMuted(me,chat,storage) {
  if (!me?.id || !chat?.id) return false;
  return chat.notifications_muted ?? legacyChatMuted(me.id,chat.id,storage) ?? false;
}

// A server UTC timestamp offsets an inaccurate device clock. DND is
// independent of legacy/account/chat preferences and expires without writes.
export function dndClockOffset(serverTime) {
  const instant = Date.parse(serverTime);
  return Number.isFinite(instant) ? instant - Date.now() : 0;
}

export function dndActive(me, now = Date.now()) {
  const expiry = Date.parse(me?.dnd_until);
  const offset = Number.isFinite(me?.dnd_clock_offset_ms) ? me.dnd_clock_offset_ms : 0;
  return Number.isFinite(expiry) && expiry > now + offset;
}

export function shouldNotify(me,chat,mentioned,storage) {
  if (dndActive(me)) return false;
  const level = notificationLevel(me,storage);
  if (level === 'off' || chatMuted(me,chat,storage)) return false;
  return level === 'all' || Boolean(mentioned) || chat?.type === 'direct';
}
