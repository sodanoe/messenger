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

export function shouldNotify(me,chat,mentioned,storage) {
  const level = notificationLevel(me,storage);
  if (level === 'off' || chatMuted(me,chat,storage)) return false;
  return level === 'all' || Boolean(mentioned) || chat?.type === 'direct';
}
