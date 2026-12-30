const SECTIONS = new Set(['favorites','channels','groups','direct','archive']);
const validSection=key=>SECTIONS.has(key)||(/^cat:[1-9]\d{0,14}$/.test(key)&&Number.isSafeInteger(Number(key.slice(4))));
const PREFIX = 'messenger:sidebar-collapsed:';
export function readCollapsedSections(account, storage) {
  if (account == null) return {};
  try {
    const parsed = JSON.parse((storage??globalThis.localStorage).getItem(PREFIX + account) || '{}');
    if (!parsed || typeof parsed !== 'object' || Array.isArray(parsed)) return {};
    return Object.fromEntries(Object.keys(parsed).filter(key => validSection(key) && parsed[key] === true).map(key => [key,true]));
  } catch { return {}; }
}
export function toggleCollapsedSection(current, key) {
  if (!validSection(key)) return current;
  const next = {...current};
  if (next[key]) delete next[key]; else next[key] = true;
  return next;
}
export function writeCollapsedSections(account, value, storage) {
  if (account == null) return;
  try { (storage??globalThis.localStorage).setItem(PREFIX + account, JSON.stringify(value)); } catch { /* private/storage-disabled browsers still work */ }
}
export function sectionUnreadCount(chats) {
  return chats.reduce((total,chat) => total + (chat.has_unread ? 1 : 0), 0);
}

export const SIDEBAR_DEFAULT=320;
const WIDTH_PREFIX='messenger:sidebar-width:';
export function sidebarWidthBounds(workspaceWidth,rightWidth=0){
  const available=Math.max(0,Number(workspaceWidth)||0);
  // Stay within the workspace even when a contact panel consumes 320px.
  // At narrow desktop sizes use the smallest allowed sidebar instead of
  // persisting a temporarily clamped width.
  const min=280;
  const max=Math.max(min,Math.min(480,Math.floor(available-Math.max(0,rightWidth)-420)));
  return {min,max};
}
export function normalizeSidebarWidth(value){
  return typeof value==='number'&&Number.isFinite(value)?Math.min(480,Math.max(280,Math.round(value))):SIDEBAR_DEFAULT;
}
export function readSidebarWidth(account,storage){
  if(account==null)return SIDEBAR_DEFAULT;
  try{
    const raw=(storage??globalThis.localStorage).getItem(WIDTH_PREFIX+account);
    return raw==null?SIDEBAR_DEFAULT:normalizeSidebarWidth(JSON.parse(raw));
  }catch{return SIDEBAR_DEFAULT;}
}
export function writeSidebarWidth(account,value,storage){
  if(account==null)return;
  try{(storage??globalThis.localStorage).setItem(WIDTH_PREFIX+account,JSON.stringify(normalizeSidebarWidth(value)));}catch{/* private mode */}
}
