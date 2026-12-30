// Device-local, explicitly imported GIF files only. No provider URLs, queries,
// remote assets or authenticated chat bytes are accepted by this module.
export const GIF_CACHE_COUNT = 20;
export const GIF_CACHE_BYTES = 32 * 1024 * 1024;
export const GIF_FILE_BYTES = 5 * 1024 * 1024;
const DB = 'messenger-local-gifs-v1';
const STORE = 'gifs';
function ownerKey(accountId) {
  const account = String(accountId ?? '');
  if (!/^[1-9]\d{0,19}$/.test(account)) throw new Error('invalid account');
  return account;
}

function requestResult(request) {
  return new Promise((resolve, reject) => {
    request.onsuccess = () => resolve(request.result);
    request.onerror = () => reject(request.error);
  });
}
function openDatabase() {
  return new Promise((resolve, reject) => {
    const request = indexedDB.open(DB, 1);
    let blocked = false;
    request.onupgradeneeded = () => {
      const store = request.result.createObjectStore(STORE, { keyPath: ['account', 'id'] });
      store.createIndex('account', 'account');
    };
    request.onblocked = () => { blocked = true; reject(new Error('database blocked')); };
    request.onerror = () => reject(request.error);
    request.onsuccess = () => {
      const db = request.result;
      if (blocked) { db.close(); return; }
      db.onversionchange = () => db.close();
      resolve(db);
    };
  });
}
async function withStore(mode, callback) {
  const db = await openDatabase();
  try {
    const transaction = db.transaction(STORE, mode);
    const complete = new Promise((resolve, reject) => {
      transaction.oncomplete = resolve;
      transaction.onabort = () => reject(transaction.error || new Error('transaction aborted'));
      transaction.onerror = () => reject(transaction.error);
    });
    // The transaction may abort while awaiting a callback request.
    complete.catch(() => {});
    try {
      const result = await callback(transaction.objectStore(STORE));
      await complete;
      return result;
    } catch (error) {
      try { transaction.abort(); } catch { /* already closed */ }
      await complete.catch(() => {});
      throw error;
    }
  } finally { db.close(); }
}
export function rankLocalGifs(rows) {
  return [...rows].sort((a,b) => b.uses - a.uses || b.lastUsed - a.lastUsed || a.id.localeCompare(b.id));
}
export function localGifEvictions(rows, newestId, count = GIF_CACHE_COUNT, bytes = GIF_CACHE_BYTES) {
  // Always make room for a newly imported GIF, evict least frequently used
  // entries first and use last interaction to break ties.
  const sorted = rankLocalGifs(rows).filter(row => row.id !== newestId);
  const newest = rows.find(row => row.id === newestId);
  if (newest && (newest.blob.size > bytes || count < 1)) throw new Error('cache bounds');
  let kept = newest ? 1 : 0, usedBytes = newest?.blob.size || 0;
  const evict = [];
  for (const row of sorted) {
    if (kept + 1 <= count && usedBytes + row.blob.size <= bytes) {
      kept += 1;
      usedBytes += row.blob.size;
    } else evict.push(row.id);
  }
  return evict;
}
async function validatedGif(file) {
  if (!(file instanceof Blob) || !file.size || file.size > GIF_FILE_BYTES) throw new Error('gif size');
  const bytes = await file.arrayBuffer();
  const header = new Uint8Array(bytes, 0, Math.min(10, file.size));
  const signature = String.fromCharCode(...header.slice(0, 6));
  if (header.length < 10 || !['GIF87a', 'GIF89a'].includes(signature)) throw new Error('gif format');
  // Refuse extreme logical canvases before attempting to decode or preview.
  const width = header[6] | header[7] << 8, height = header[8] | header[9] << 8;
  if (!width || !height || width > 4096 || height > 4096 || width * height > 8_388_608) throw new Error('gif dimensions');
  if (!globalThis.crypto?.subtle) throw new Error('secure context required');
  const hash = new Uint8Array(await crypto.subtle.digest('SHA-256', bytes));
  const id = Array.from(hash, b => b.toString(16).padStart(2, '0')).join('');
  const base = Array.from(String(file.name || 'image.gif'), character => {
    const code = character.codePointAt(0);
    return code < 32 || code === 127 || character === '/' || character === '\\' ? '_' : character;
  }).join('').slice(0, 120);
  const name = /\.gif$/i.test(base) ? base : base + '.gif';
  return { id, name, blob: new Blob([bytes], { type: 'image/gif' }) };
}
export async function listLocalGifs(accountId) {
  const account = ownerKey(accountId);
  return withStore('readonly', async store => rankLocalGifs(await requestResult(store.index('account').getAll(account))));
}
export async function importLocalGif(accountId, file) {
  const account = ownerKey(accountId), data = await validatedGif(file);
  return withStore('readwrite', async store => {
    const rows = await requestResult(store.index('account').getAll(account));
    const existing = rows.find(row => row.id === data.id);
    const row = { ...data, account, uses: existing?.uses ?? 0, lastUsed: Date.now() };
    for (const id of localGifEvictions([...rows.filter(item => item.id !== data.id), row], data.id)) await requestResult(store.delete([account, id]));
    await requestResult(store.put(row));
    return row.id;
  });
}
export async function selectLocalGif(accountId, id) {
  const account = ownerKey(accountId);
  return withStore('readonly', async store => {
    const row = await requestResult(store.get([account, id]));
    return row ? new File([row.blob], row.name, { type: 'image/gif' }) : null;
  });
}
export async function markLocalGifUsed(accountId, id) {
  const account = ownerKey(accountId);
  return withStore('readwrite', async store => {
    const row = await requestResult(store.get([account, id]));
    if (row) await requestResult(store.put({ ...row, uses: Math.min(row.uses + 1, Number.MAX_SAFE_INTEGER), lastUsed: Date.now() }));
  });
}
export async function removeLocalGif(accountId, id) {
  const account = ownerKey(accountId);
  return withStore('readwrite', async store => { await requestResult(store.delete([account, id])); });
}
export async function clearLocalGifs(accountId) {
  const account = ownerKey(accountId);
  return withStore('readwrite', async store => {
    const rows = await requestResult(store.index('account').getAllKeys(account));
    for (const key of rows) await requestResult(store.delete(key));
  });
}
