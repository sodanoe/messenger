const SECTIONS = new Set(['favorites','channels','groups','direct','archive']);
const PREFIX = 'messenger:sidebar-collapsed:';
export function readCollapsedSections(account, storage = globalThis.localStorage) {
  if (account == null) return {};
  try {
    const parsed = JSON.parse(storage.getItem(PREFIX + account) || '{}');
    if (!parsed || typeof parsed !== 'object' || Array.isArray(parsed)) return {};
    return Object.fromEntries([...SECTIONS].filter(key => parsed[key] === true).map(key => [key,true]));
  } catch { return {}; }
}
export function toggleCollapsedSection(current, key) {
  if (!SECTIONS.has(key)) return current;
  const next = {...current};
  if (next[key]) delete next[key]; else next[key] = true;
  return next;
}
export function writeCollapsedSections(account, value, storage = globalThis.localStorage) {
  if (account == null) return;
  try { storage.setItem(PREFIX + account, JSON.stringify(value)); } catch { /* private/storage-disabled browsers still work */ }
}
export function sectionUnreadCount(chats) {
  return chats.reduce((total,chat) => total + (chat.has_unread ? 1 : 0), 0);
}
