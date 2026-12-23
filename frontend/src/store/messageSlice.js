function hideDeletedQuote(msg, deletedIds) {
  return deletedIds.has(msg.reply_to?.id) ? { ...msg, reply_to: null } : msg;
}

export const messageSlice = (set) => ({
  // ── Messages ──────────────────────────────────────────
  messages: [],
  syncCursor: null,
  deletedIds: new Set(),
  nextCursor: null,
  hasMore: false,

  // Ответ истории может прийти после нового сообщения по WebSocket.
  mergeHistory: (version, messages, nextCursor, syncCursor) =>
    set((state) => {
      if (state.chatVersion !== version) return state;
      const byId = new Map(state.messages.map(m => [m.id, m]));
      for (const msg of messages) {
        if (state.deletedIds.has(msg.id)) continue;
        if (!byId.has(msg.id) || byId.get(msg.id).replay) {
          byId.set(msg.id, hideDeletedQuote(msg, state.deletedIds));
        }
      }
      return {
        messages: [...byId.values()].sort((a, b) => a.id - b.id),
        nextCursor,
        syncCursor: state.syncCursor ?? syncCursor ?? null,
        hasMore: nextCursor != null,
      };
    }),

  // После разрыва сверяем загруженный диапазон с сервером. Сохраняем
  // события, которые пришли по сокету уже во время синхронизации.
  syncHistory: (version, before, restored, cursor, syncCursor = null) =>
    set(state => {
      if (version !== state.chatVersion) return state;
      const old = new Map(before.map(m => [m.id, m]));
      const byId = new Map(restored.filter(m => !state.deletedIds.has(m.id))
        .map(m => [m.id, hideDeletedQuote(m, state.deletedIds)]));
      let loadedOlder = false;
      for (const msg of state.messages) {
        if (before.length && msg.id < before[0].id) loadedOlder = true;
        if ((!old.has(msg.id) && !msg.replay) || (byId.has(msg.id) && old.get(msg.id) !== msg && !msg.replay)) {
          byId.set(msg.id, msg);
        }
      }
      const nextCursor = loadedOlder ? state.nextCursor : cursor;
      return {
        messages: [...byId.values()].sort((a,b) => a.id - b.id),
        syncCursor, nextCursor, hasMore: nextCursor != null,
        galleryVersion: state.galleryVersion + 1,
        replyTo: byId.has(state.replyTo?.id) ? state.replyTo : null,
      };
    }),

  // Only HTTP pages advance the checkpoint. Live events can arrive out of order.
  applyChanges: (version, after, page) => set(state => {
    if (version !== state.chatVersion || state.syncCursor !== after) return state;
    const syncCursor = page.sync_cursor;
    if (!page.messages.length && !page.deleted_ids.length) {
      return state.syncCursor === syncCursor ? state : { syncCursor };
    }
    const deletedIds = new Set([...state.deletedIds, ...page.deleted_ids]);
    const changes = new Map(page.messages.map(m => [m.id, m]));
    const items = new Map(state.messages.filter(m => !deletedIds.has(m.id)).map(m => [m.id, m]));
    for (const [id, msg] of changes) {
      const current = items.get(id);
      if (deletedIds.has(id) || (!current && state.hasMore && id < state.nextCursor)) continue;
      if (current?.change_version > msg.change_version) continue;
      items.set(id, msg);
    }
    const messages = [...items.values()].sort((a, b) => a.id - b.id).map(msg => {
      if (!msg.reply_to) return msg;
      const id = msg.reply_to.id;
      if (deletedIds.has(id)) return { ...msg, reply_to: null };
      if (!changes.has(id)) return msg;
      const source = items.get(id) || changes.get(id);
      return { ...msg, reply_to: { ...msg.reply_to, content: source.content.slice(0, 120), media_url: source.media_url } };
    });
    let replyTo = state.replyTo;
    if (deletedIds.has(replyTo?.id)) replyTo = null;
    if (replyTo && changes.has(replyTo.id)) {
      replyTo = { ...replyTo, content: (items.get(replyTo.id) || changes.get(replyTo.id)).content };
    }
    return { syncCursor, deletedIds, messages, replyTo, galleryVersion: state.galleryVersion + 1 };
  }),

  addMessage: (msg) =>
    set((state) => {
      if (state.deletedIds.has(msg.id) || state.messages.some((m) => m.id === msg.id)) return state;
      const messages = [...state.messages, hideDeletedQuote(msg, state.deletedIds)];
      if (messages.at(-2)?.id > msg.id) messages.sort((a, b) => a.id - b.id);
      return { messages, galleryVersion: state.galleryVersion + (msg.media_url ? 1 : 0) };
    }),

  removeMessage: (msgId) =>
    set((state) => {
      const deletedIds = new Set(state.deletedIds).add(msgId);
      return {
        deletedIds,
        galleryVersion: state.galleryVersion + 1,
        replyTo: state.replyTo?.id === msgId ? null : state.replyTo,
        messages: state.messages.filter(m => m.id !== msgId)
          .map(m => hideDeletedQuote(m, deletedIds)),
      };
    }),

  editMessage: (id, content, version) => set(state => {
    if (state.messages.find(m => m.id === id)?.change_version > version) return state;
    return {
      messages: state.messages.map(m => {
        if (m.id === id) return { ...m, content, change_version: version ?? m.change_version };
        if (m.reply_to?.id === id) return { ...m, reply_to: { ...m.reply_to, content: content.slice(0, 120) } };
        return m;
      }),
      replyTo: state.replyTo?.id === id ? { ...state.replyTo, content } : state.replyTo,
    };
  }),

  updateMessageReactions: (msgId, reactions, version) =>
    set((state) => ({
      messages: state.messages.map((m) =>
        m.id === msgId && !(m.change_version > version) ? { ...m, reactions, change_version: version ?? m.change_version } : m
      ),
    })),
});
