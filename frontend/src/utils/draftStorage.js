import { canonicalizeRich,RICH_FORMAT } from './richContent.js';
// Text drafts are device-local. The currently verified account owns the
// namespace; never load another account's data or persist auth/media/retries.
const PREFIX = 'msng_draft_v1:';
const OWNER = 'msng_draft_owner_v1';
const MAX_RICH_DRAFT = 200000; // canonical document plus small tagged envelope
const MAX_TEXT = 65536; // UTF-16 units, sufficient for 32,768 Unicode characters.
const validId = value => /^-?[1-9]\d*$/.test(String(value)) && Number.isSafeInteger(Number(value));
const accountId = value => validId(value) && Number(value) > 0 ? String(value) : null;
const validDraft = (type,key) => type === 'chat' ? validId(key) : type === 'thread' &&
  String(key).split(':').length === 2 && String(key).split(':').every(id => Boolean(accountId(id)));
const prefix = marker => `${PREFIX}${marker}:`;
const storageKey = (marker,type,key) => `${prefix(marker)}${type}:${key}`;
const markerOwner = marker => /^(\d+):[a-z0-9-]+$/.exec(marker || '')?.[1] || null;
const generation = () => globalThis.crypto?.randomUUID?.() || `${Date.now().toString(36)}-${Math.random().toString(36).slice(2)}`;
const keys = storage => Array.from({length:storage.length},(_,i) => storage.key(i)).filter(Boolean);
const empty = () => ({drafts:{},threadDrafts:{}});

export function createDraftStorage({getStorage = () => globalThis.localStorage, delay = 250, onError = () => {}} = {}) {
  const pending = new Map(), failed = new Set();
  let owner = null, marker = null, available = false;

  function cancel(key) {
    const item = pending.get(key);
    if (item) clearTimeout(item.timer);
    pending.delete(key);
    failed.delete(key);
  }
  function error() { onError(); }
  function commit(key) {
    const item = pending.get(key);
    if (!item) return !failed.has(key);
    clearTimeout(item.timer);
    pending.delete(key);
    try {
      const storage = getStorage();
      // A stale tab must not resurrect a previous account's drafts.
      if (!marker || storage.getItem(OWNER) !== marker || !key.startsWith(prefix(marker))) {
        failed.add(key);
        return false;
      }
      if (item.text.length > (item.rich?MAX_RICH_DRAFT:MAX_TEXT)) {
        storage.removeItem(key); // an old, different draft must not reappear
        throw new Error('draft too large');
      }
      if (item.text) storage.setItem(key,item.text);
      else storage.removeItem(key);
      if (storage.getItem(OWNER) !== marker) {
        storage.removeItem(key); // generation-specific, cannot erase the new session
        failed.add(key);
        return false;
      }
      available = true;
      failed.delete(key);
      return true;
    } catch {
      failed.add(key);
      error();
      return false;
    }
  }
  function open(id) {
    const next = accountId(id);
    if (!next) return empty();
    if (owner !== next) {
      for (const key of [...pending.keys()]) cancel(key);
      failed.clear();
    }
    owner = next;
    const result = empty();
    try {
      const storage = getStorage();
      const previous = storage.getItem(OWNER);
      // A new generation is created after logout or switching accounts. Its
      // separate keys prevent a lingering old tab from overwriting new drafts.
      marker = markerOwner(previous) === owner ? previous : `${owner}:${generation()}`;
      if (previous !== marker) storage.setItem(OWNER,marker);
      // Remove only this app's drafts from other generations, not settings.
      for (const key of keys(storage)) {
        if (key.startsWith(PREFIX) && !key.startsWith(prefix(marker))) storage.removeItem(key);
      }
      for (const key of keys(storage)) {
        if (!key.startsWith(prefix(marker))) continue;
        const [,type,draftKey] = /^(chat|thread|rich-chat|rich-thread):(.*)$/.exec(key.slice(prefix(marker).length)) || [];
        if(type==='rich-chat'||type==='rich-thread'){
          const scope=type.slice(5);
          if(!validDraft(scope,draftKey))continue;
          const raw=storage.getItem(key);
          const map=scope==='chat'?(result.richDrafts??={}):(result.richThreadDrafts??={});
          try {
            if(!raw||raw.length>MAX_RICH_DRAFT)throw new Error('Invalid rich draft');
            const value=JSON.parse(raw);
            if(value?.format!==RICH_FORMAT||!Object.hasOwn(value,'rich_content')||Object.keys(value).some(key=>!['format','rich_content','active'].includes(key))||Object.hasOwn(value,'active')&&value.active!==false)throw new Error('Invalid rich draft');
            const {doc,content}=canonicalizeRich(value.rich_content);
            map[draftKey]={format:RICH_FORMAT,rich_content:doc,content,...(value.active===false?{active:false}:{})};
          }catch{
            // Preserve the record; require explicit discard, never interpret
            // an unknown/corrupt rich draft as Markdown or send its bytes.
            map[draftKey]={format:'unavailable-rich-draft',content:''};
          }
          continue;
        }
        if (!validDraft(type,draftKey)) continue;
        const value = storage.getItem(key);
        if (!value || value.length > MAX_TEXT) continue;
        if (type === 'chat') result.drafts[draftKey] = value;
        else result.threadDrafts[draftKey] = {content:value};
      }
      available = true;
    } catch { available = false; error(); }
    return result;
  }
  function write(id,type,key,text) {
    if (!owner || !marker || accountId(id) !== owner || !validDraft(type,key) || typeof text !== 'string') return;
    const fullKey = storageKey(marker,type,key);
    cancel(fullKey);
    pending.set(fullKey,{text,timer:null});
    if (!text) commit(fullKey); // clear promptly after sending/deleting text
    else pending.get(fullKey).timer = setTimeout(() => commit(fullKey),delay);
  }
  function writeRich(id,type,key,value) {
    if(!owner||!marker||accountId(id)!==owner||!validDraft(type,key))return;
    const fullKey=storageKey(marker,'rich-'+type,key);
    let text='';
    if(value!==null){
      try{
        if(value?.format!==RICH_FORMAT)throw new Error('Invalid rich draft');
        const {doc}=canonicalizeRich(value.rich_content);
        text=JSON.stringify({format:RICH_FORMAT,rich_content:doc,...(value.active===false?{active:false}:{})});
      }catch{error();return;}
    }
    cancel(fullKey);
    pending.set(fullKey,{text,timer:null,rich:true});
    if(!text)commit(fullKey);
    else pending.get(fullKey).timer=setTimeout(()=>commit(fullKey),delay);
  }
  function flush() {
    let ok = true;
    for (const key of [...pending.keys()]) if (!commit(key)) ok = false;
    try { return ok && available && failed.size === 0 && Boolean(marker) && getStorage().getItem(OWNER) === marker; }
    catch { return false; }
  }
  function purge(id = owner) {
    const target = accountId(id);
    if (!target) return;
    const accountPrefix = prefix(target);
    for (const key of [...pending.keys(),...failed]) if (key.startsWith(accountPrefix)) cancel(key);
    try {
      const storage = getStorage();
      const current = storage.getItem(OWNER);
      // If the same account has logged in again, an old tab must clean its
      // own generation only, leaving the new generation untouched.
      const stale = owner === target && marker && markerOwner(current) === target && current !== marker;
      const removePrefix = stale ? prefix(marker) : accountPrefix;
      if (!stale && markerOwner(current) === target) storage.removeItem(OWNER);
      for (const key of keys(storage)) if (key.startsWith(removePrefix)) storage.removeItem(key);
    } catch { error(); }
    if (owner === target) { owner = null; marker = null; available = false; }
  }
  function purgeStored() {
    try { purge(markerOwner(getStorage().getItem(OWNER))); } catch { error(); }
  }
  function prune(id,chatIds) {
    const target = accountId(id);
    if (!target || target !== owner) return;
    try {
      const storage = getStorage();
      if (!marker || storage.getItem(OWNER) !== marker) return;
      const candidates = new Set([...keys(storage),...pending.keys(),...failed]);
      for (const key of candidates) {
        if (!key.startsWith(prefix(marker))) continue;
        const [type,rawId] = key.slice(prefix(marker).length).split(':');
        const chatId = Number(rawId);
        if (chatIds.has(chatId) || (type === 'chat'||type==='rich-chat') && chatId < 0) continue;
        cancel(key);
        storage.removeItem(key);
      }
    } catch { error(); }
  }
  return {open,write,writeRich,flush,purge,purgeStored,prune};
}

export const draftStorage = createDraftStorage({onError:() => {
  globalThis.window?.dispatchEvent?.(new Event('msng:draft-storage-error'));
}});
