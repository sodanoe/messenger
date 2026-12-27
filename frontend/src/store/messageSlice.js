import { richFields,quoteContent,isFormattedMessage,richDraft,canonicalStringify } from '../utils/richContent';
import { draftStorage } from '../utils/draftStorage';

function isImageMedia(msg) {
  return Boolean(msg?.media_url && !msg.attachment && !msg.media_url.endsWith('.bin'));
}

function bumpThreadRoot(state, rootId) {
  const revisions = new Map(state.threadRootRevisions);
  revisions.set(rootId, (revisions.get(rootId) || 0) + 1);
  return {threadRootRevisions:revisions,threadDirectoryRevision:state.threadDirectoryRevision+1};
}

function hideDeletedQuote(msg, deletedIds) {
  return deletedIds.has(msg.reply_to?.id) ? { ...msg, reply_to: null } : msg;
}

function rememberThreadCount(counts, msg) {
  if (msg.thread_root_id != null || !Number.isInteger(msg.thread_reply_count)) return;
  const version = msg.change_version ?? 0;
  if (!counts.has(msg.id) || counts.get(msg.id).version <= version) {
    counts.set(msg.id, { count: msg.thread_reply_count, version });
  }
}

function decorateThreadCount(msg, counts) {
  const entry = counts.get(msg.id);
  return entry && entry.count !== msg.thread_reply_count ? { ...msg, thread_reply_count: entry.count } : msg;
}

// A delivery version is global to the message, but edit/reaction events are
// partial snapshots. Keep independent watermarks so either ordering converges.
function fieldVersion(message, field) {
  return message?.[field] ?? message?.change_version ?? 0;
}

function applySnapshot(current, incoming) {
  if (!current) return incoming;
  if (current.change_version === undefined && incoming.change_version === undefined) return incoming;
  const version = incoming.change_version ?? 0;
  const contentVersion = fieldVersion(current, '_contentVersion');
  const reactionVersion = fieldVersion(current, '_reactionVersion');
  const preserveContent = contentVersion > version || (isFormattedMessage(current)&&!isFormattedMessage(incoming));
  const preserveReactions = reactionVersion > version;
  const next = {
    ...incoming,
    ...(preserveContent ? {
      content: current.content, ...richFields(current), mentions: current.mentions,
      group_mention: current.group_mention, group_mentioned: current.group_mentioned,
    } : {}),
    ...(preserveReactions ? { reactions: current.reactions } : {}),
    _contentVersion: preserveContent?contentVersion:Math.max(version, contentVersion),
    _reactionVersion: Math.max(version, reactionVersion),
    change_version: Math.max(version, current.change_version ?? 0),
  };
  // HTTP deliberately does not expose group-recipient membership. Retain the
  // live per-viewer bit only while the same group mention is still present.
  if (!preserveContent && incoming.group_mentioned === undefined &&
      incoming.group_mention && incoming.group_mention === current.group_mention &&
      current.group_mentioned === true) next.group_mentioned = true;
  return next;
}

export const messageSlice = (set) => ({
  // ── Messages ──────────────────────────────────────────
  messages: [],
  threadCounts: new Map(),
  threadRevision: 0,
  threadRootRevisions: new Map(),
  threadDirectoryRevision: 0,
  threadDrafts: {},
  richThreadDrafts:{},
  syncCursor: null,
  deletedIds: new Set(),
  nextCursor: null,
  hasMore: false,

  // Ответ истории может прийти после нового сообщения по WebSocket.
  mergeHistory: (version, messages, nextCursor, syncCursor) =>
    set((state) => {
      if (state.chatVersion !== version) return state;
      const threadCounts = new Map(state.threadCounts);
      const byId = new Map(state.messages.map(m => [m.id, m]));
      for (const msg of messages) {
        if (state.deletedIds.has(msg.id) || msg.thread_root_id != null) continue;
        rememberThreadCount(threadCounts, msg);
        if (!byId.has(msg.id) || byId.get(msg.id).replay) {
          byId.set(msg.id, hideDeletedQuote(msg, state.deletedIds));
        }
      }
      return {
        messages: [...byId.values()].sort((a, b) => a.id - b.id).map(msg => decorateThreadCount(msg, threadCounts)),
        threadCounts,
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
      const threadCounts = new Map(state.threadCounts);
      for (const msg of restored) rememberThreadCount(threadCounts, msg);
      const byId = new Map(restored.filter(m => !state.deletedIds.has(m.id) && m.thread_root_id == null)
        .map(m => [m.id, hideDeletedQuote(m, state.deletedIds)]));
      let loadedOlder = false;
      for (const msg of state.messages) {
        if (before.length && msg.id < before[0].id) loadedOlder = true;
        if (!msg.replay && byId.has(msg.id)) {
          const snapshot = byId.get(msg.id);
          // Old servers and optimistic local edits may have no version.
          if (old.get(msg.id) !== msg && msg.change_version === undefined && snapshot.change_version === undefined) {
            byId.set(msg.id, msg);
          } else {
            byId.set(msg.id, applySnapshot(msg, snapshot));
          }
        } else if (!old.has(msg.id) && !msg.replay) {
          byId.set(msg.id, msg);
        }
      }
      const nextCursor = loadedOlder ? state.nextCursor : cursor;
      return {
        messages: [...byId.values()].sort((a,b) => a.id - b.id).map(msg => {
          const source=byId.get(msg.reply_to?.id);
          const next=isFormattedMessage(source)?{...msg,reply_to:{...msg.reply_to,...quoteContent(source)}}:msg;
          return decorateThreadCount(next,threadCounts);
        }),
        threadCounts, threadRevision: state.threadRevision + 1,
        syncCursor, nextCursor, hasMore: nextCursor != null,
        galleryVersion: state.galleryVersion + 1,
        filesVersion: state.filesVersion + 1,
        replyTo: byId.has(state.replyTo?.id) ? (isFormattedMessage(byId.get(state.replyTo.id))?{...state.replyTo,...quoteContent(byId.get(state.replyTo.id))}:state.replyTo) : null,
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
    const threadCounts = new Map(state.threadCounts);
    for (const id of page.deleted_ids) threadCounts.delete(id);
    const changes = new Map(page.messages.map(m => [m.id, m]));
    const items = new Map(state.messages.filter(m => !deletedIds.has(m.id)).map(m => [m.id, m]));
    for (const [id, msg] of changes) {
      if (msg.thread_root_id != null) continue;
      rememberThreadCount(threadCounts, msg);
      const current = items.get(id);
      if (deletedIds.has(id) || (!current && state.hasMore && id < state.nextCursor)) continue;
      items.set(id, applySnapshot(current, msg));
    }
    const messages = [...items.values()].sort((a, b) => a.id - b.id).map(m => decorateThreadCount(m, threadCounts)).map(msg => {
      if (!msg.reply_to) return msg;
      const id = msg.reply_to.id;
      if (deletedIds.has(id)) return { ...msg, reply_to: null };
      if (!changes.has(id)) return msg;
      const source = items.get(id) || changes.get(id);
      return { ...msg, reply_to: { ...msg.reply_to, ...quoteContent(source), media_url: source.media_url, attachment: source.attachment } };
    });
    let replyTo = state.replyTo;
    if (deletedIds.has(replyTo?.id)) replyTo = null;
    if (replyTo && changes.has(replyTo.id)) {
      const source=items.get(replyTo.id)||changes.get(replyTo.id);
      replyTo = { ...replyTo, ...(isFormattedMessage(source)?quoteContent(source):{content:source.content}) };
    }
    const before = new Map(state.messages.map(msg => [msg.id,msg]));
    const relevant = page.messages.some(msg => msg.thread_root_id != null || (before.get(msg.id)?.change_version ?? -1) < (msg.change_version ?? 0))
      || page.deleted_ids.some(id => !state.deletedIds.has(id));
    const galleryChanged = page.messages.some(isImageMedia) ||
      page.deleted_ids.some(id => !state.deletedIds.has(id) && (!before.has(id) || isImageMedia(before.get(id))));
    const filesChanged = page.messages.some(msg => Boolean(msg.attachment)) ||
      page.deleted_ids.some(id => !state.deletedIds.has(id) && (!before.has(id) || Boolean(before.get(id)?.attachment)));
    return { syncCursor, deletedIds, messages, replyTo, threadCounts,
      threadRevision: state.threadRevision + (relevant ? 1 : 0),
      galleryVersion: state.galleryVersion + (galleryChanged ? 1 : 0),
      filesVersion: state.filesVersion + (filesChanged ? 1 : 0) };
  }),

  addMessage: (msg) =>
    set((state) => {
      if (msg.thread_root_id != null) return { ...bumpThreadRoot(state,msg.thread_root_id), galleryVersion: state.galleryVersion + (isImageMedia(msg) ? 1 : 0), filesVersion: state.filesVersion + (msg.attachment ? 1 : 0) };
      if (state.deletedIds.has(msg.id) || state.messages.some((m) => m.id === msg.id)) return state;
      const messages = [...state.messages, decorateThreadCount(hideDeletedQuote(msg, state.deletedIds), state.threadCounts)];
      if (messages.at(-2)?.id > msg.id) messages.sort((a, b) => a.id - b.id);
      return { messages, galleryVersion: state.galleryVersion + (isImageMedia(msg) ? 1 : 0), filesVersion: state.filesVersion + (msg.attachment ? 1 : 0) };
    }),

  removeMessage: (msgId) =>
    set((state) => {
      if (state.deletedIds.has(msgId)) return state;
      const deletedIds = new Set(state.deletedIds).add(msgId);
      const threadCounts = new Map(state.threadCounts);
      const removed = state.messages.find(m => m.id === msgId);
      threadCounts.delete(msgId);
      return {
        deletedIds, threadCounts, threadRevision: state.threadRevision + 1,
        galleryVersion: state.galleryVersion + 1,
        filesVersion: state.filesVersion + (!removed || removed.attachment ? 1 : 0),
        replyTo: state.replyTo?.id === msgId ? null : state.replyTo,
        messages: state.messages.filter(m => m.id !== msgId)
          .map(m => hideDeletedQuote(m, deletedIds)),
      };
    }),

  editMessage: (id, content, version, mentions, groupMention, fields) => set(state => {
    const current = state.messages.find(m => m.id === id);
    if (version !== undefined && fieldVersion(current, '_contentVersion') > version) return state;
    if(isFormattedMessage(current)&&!isFormattedMessage(fields))return state;
    const source={content,...richFields(fields)};
    return {
      threadRevision: state.threadRevision + 1,
      messages: state.messages.map(m => {
        if (m.id === id) return { ...m, ...source,
          _contentVersion: version ?? fieldVersion(m, '_contentVersion'),
          _reactionVersion: fieldVersion(m, '_reactionVersion'),
          change_version: version === undefined ? m.change_version : Math.max(version, m.change_version ?? 0),
          ...(mentions !== undefined ? {mentions} : {}),
          ...(groupMention !== undefined ? {group_mention:groupMention} : {}),
          ...(groupMention === null ? {group_mentioned:false} : {}) };
        if (m.reply_to?.id === id && (!isFormattedMessage(m.reply_to)||isFormattedMessage(source))) return { ...m, reply_to: { ...m.reply_to, ...quoteContent(source) } };
        return m;
      }),
      replyTo: state.replyTo?.id === id && (!isFormattedMessage(state.replyTo)||isFormattedMessage(source)) ? { ...state.replyTo, ...(isFormattedMessage(source)?quoteContent(source):{content}) } : state.replyTo,
    };
  }),

  updateMessageReactions: (msgId, reactions, version) =>
    set((state) => ({
      threadRevision: state.threadRevision + 1,
      messages: state.messages.map((m) =>
        m.id === msgId && !(fieldVersion(m, '_reactionVersion') > version) ? {
          ...m, reactions, _contentVersion: fieldVersion(m, '_contentVersion'),
          _reactionVersion: version ?? fieldVersion(m, '_reactionVersion'),
          change_version: version === undefined ? m.change_version : Math.max(version, m.change_version ?? 0),
        } : m
      ),
    })),
  updateThreadCount: (rootId, count, version) => set(state => {
    if (state.threadCounts.get(rootId)?.version > version) return state;
    const threadCounts = new Map(state.threadCounts);
    threadCounts.set(rootId, { count, version });
    return {
      threadCounts, ...bumpThreadRoot(state,rootId),
      messages: state.messages.map(msg => decorateThreadCount(msg, threadCounts)),
    };
  }),
  refreshThreads: (rootId = null) => set(state => rootId == null
    ? {threadRevision:state.threadRevision+1} : bumpThreadRoot(state,rootId)),
  saveThreadDraft: (key, patch, sessionVersion) => set(state => {
    if (sessionVersion !== state.sessionVersion || (state.chatsLoaded && !state.chats.some(chat => chat.id === Number(key.split(':')[0])))) return state;
    if (state.me?.id && typeof patch.content === 'string') draftStorage.write(state.me.id,'thread',key,patch.content);
    return { threadDrafts: { ...state.threadDrafts, [key]: { ...state.threadDrafts[key], ...patch } } };
  }),
  saveRichThreadDraft:(key,input,session,active=true)=>set(state=>{
    if(session!==state.sessionVersion||(state.chatsLoaded&&!state.chats.some(chat=>chat.id===Number(key.split(':')[0]))))return state;
    const value=input===null?null:{...richDraft(input),...(active?{}:{active:false})};
    if(value&&state.richThreadDrafts[key]?.rich_content&&canonicalStringify(value.rich_content)===canonicalStringify(state.richThreadDrafts[key].rich_content)&&value.active===state.richThreadDrafts[key].active)return state;
    if(state.me?.id)draftStorage.writeRich(state.me.id,'thread',key,value);
    const richThreadDrafts={...state.richThreadDrafts};
    if(value)richThreadDrafts[key]=value;else delete richThreadDrafts[key];
    return {richThreadDrafts};
  }),
  clearThreadDraft: (key, sessionVersion) => set(state => {
    if (sessionVersion !== state.sessionVersion) return state;
    if (state.me?.id) draftStorage.write(state.me.id,'thread',key,'');
    const threadDrafts = { ...state.threadDrafts };
    delete threadDrafts[key];
    return { threadDrafts };
  }),
});
