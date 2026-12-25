// Short-lived, memory-only cache for files already authorized by the API.
// A visible consumer holds a reference so eviction never revokes its image.
export function createPrivateImageCache({
  load,
  createUrl = blob => URL.createObjectURL(blob),
  revokeUrl = url => URL.revokeObjectURL(url),
  idleMs = 60_000,
  pendingGraceMs = 1500,
  maxIdleEntries = 80,
  maxIdleBytes = 32 * 1024 * 1024,
}) {
  const entries = new Map();
  const keyFor = (path, session) => JSON.stringify([session, path]);

  function discard(entry) {
    if (entries.get(entry.key) !== entry) return;
    entries.delete(entry.key);
    clearTimeout(entry.timer);
    entry.controller.abort();
    if (entry.url) revokeUrl(entry.url);
  }

  function trim() {
    const idle = [...entries.values()].filter(entry => !entry.refs)
      .sort((a, b) => a.idleSince - b.idleSince);
    let bytes = idle.reduce((total, entry) => total + entry.size, 0);
    while (idle.length > maxIdleEntries || bytes > maxIdleBytes) {
      const entry = idle.shift();
      bytes -= entry.size;
      discard(entry);
    }
  }

  function schedule(entry) {
    if (entry.refs || entries.get(entry.key) !== entry) return;
    clearTimeout(entry.timer);
    entry.idleSince = Date.now();
    entry.timer = setTimeout(() => discard(entry), entry.url ? idleMs : pendingGraceMs);
    trim();
  }

  function expired(entry) {
    return !entry.refs && entry.url && Date.now() - entry.idleSince >= idleMs;
  }

  function acquire(path, session) {
    const key = keyFor(path, session);
    let entry = entries.get(key);
    if (entry && expired(entry)) {
      discard(entry);
      entry = null;
    }
    if (!entry) {
      entry = { key, refs: 0, url: null, size: 0, controller: new AbortController() };
      entries.set(key, entry);
      const current = entry;
      current.promise = Promise.resolve().then(() => {
        if (current.controller.signal.aborted) throw new Error('Image request cancelled');
        return load(path, current.controller.signal);
      }).then(blob => {
        if (current.controller.signal.aborted) throw new Error('Image request cancelled');
        if (!blob?.type?.startsWith('image/')) throw new Error('Not an image');
        current.size = blob.size;
        current.url = createUrl(blob);
        if (!current.refs) schedule(current);
        return current.url;
      }).catch(error => {
        discard(current);
        throw error;
      });
    }
    clearTimeout(entry.timer);
    entry.refs++;
    let released = false;
    return {
      promise: entry.promise,
      release() {
        if (released) return;
        released = true;
        entry.refs--;
        if (!entry.refs) schedule(entry);
      },
    };
  }

  return {
    acquire,
    peek(path, session) {
      const entry = entries.get(keyFor(path, session));
      return entry && !expired(entry) ? entry.url : null;
    },
    clear() {
      for (const entry of entries.values()) discard(entry);
    },
  };
}
