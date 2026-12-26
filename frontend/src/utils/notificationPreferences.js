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

export function temporaryDndActive(me, now = Date.now()) {
  const expiry = Date.parse(me?.dnd_until);
  const offset = Number.isFinite(me?.dnd_clock_offset_ms) ? me.dnd_clock_offset_ms : 0;
  return Number.isFinite(expiry) && expiry > now + offset;
}

const quietHoursFormatters = new Map();

export function sameDndSchedule(a,b) {
  return a === b || Boolean(a && b && a.start_minute === b.start_minute &&
    a.end_minute === b.end_minute && a.timezone === b.timezone);
}

export function scheduledDndActive(me, now = Date.now()) {
  const schedule = me?.dnd_schedule;
  if (!schedule) return false;
  const {start_minute:start,end_minute:end,timezone} = schedule;
  // A client that cannot interpret an enabled schedule errs on the side of silence.
  if (!Number.isInteger(start) || !Number.isInteger(end) || start < 0 || end < 0 ||
      start > 1439 || end > 1439 || start === end || !timezone) return true;
  try {
    let formatter = quietHoursFormatters.get(timezone);
    if (!formatter) {
      formatter = new Intl.DateTimeFormat('en-GB',{timeZone:timezone,hour:'2-digit',minute:'2-digit',hourCycle:'h23'});
      if (quietHoursFormatters.size >= 8) quietHoursFormatters.clear();
      quietHoursFormatters.set(timezone,formatter);
    }
    const offset = Number.isFinite(me?.dnd_clock_offset_ms) ? me.dnd_clock_offset_ms : 0;
    const parts = formatter.formatToParts(new Date(now+offset));
    const hour = Number(parts.find(p=>p.type === 'hour')?.value);
    const minute = Number(parts.find(p=>p.type === 'minute')?.value);
    if (!Number.isInteger(hour) || hour < 0 || hour > 23 ||
        !Number.isInteger(minute) || minute < 0 || minute > 59) return true;
    const local = hour*60+minute;
    return start < end ? local >= start && local < end : local >= start || local < end;
  } catch { return true; }
}

export function dndActive(me, now = Date.now()) {
  return temporaryDndActive(me,now) || scheduledDndActive(me,now);
}

export function shouldNotify(me,chat,mentioned,storage) {
  if (dndActive(me)) return false;
  const level = notificationLevel(me,storage);
  if (level === 'off' || chatMuted(me,chat,storage)) return false;
  return level === 'all' || Boolean(mentioned) || chat?.type === 'direct';
}
