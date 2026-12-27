// A presentation-only preference shared by all composer surfaces for the
// verified account. No message content, format, cursor or draft is stored.
export const formattingKey = account => account == null ? null : 'messenger:formatting-open:'+account;
const memory = new Map();
const listeners = new Set();

export function readFormattingPreference(account, storage) {
  const key=formattingKey(account);
  if (!key) return false;
  if (memory.has(key)) return memory.get(key);
  try { return (storage ?? globalThis.localStorage).getItem(key)==='true'; } catch { return false; }
}

export function writeFormattingPreference(account, open, storage) {
  const key=formattingKey(account);
  if (!key) return;
  try {
    (storage ?? globalThis.localStorage).setItem(key,open?'true':'false');
    memory.delete(key);
  } catch { memory.set(key,Boolean(open)); }
  listeners.forEach(listener=>listener());
}

export function subscribeFormattingPreference(listener) {
  listeners.add(listener);
  const external=event=>{
    if (event.key===null || event.key.startsWith('messenger:formatting-open:')) {
      if(event.key===null) memory.clear(); else memory.delete(event.key);
      listener();
    }
  };
  globalThis.addEventListener?.('storage',external);
  return ()=>{listeners.delete(listener);globalThis.removeEventListener?.('storage',external);};
}
