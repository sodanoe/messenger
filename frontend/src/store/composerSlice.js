import { richDraft,canonicalStringify } from '../utils/richContent';
import { draftStorage } from '../utils/draftStorage';

export const composerSlice = (set, get) => ({
  directDraftSends: {},
  composerOperations: 0,
  beginComposerOperation: session => set(state => state.sessionVersion === session
    ? {composerOperations: state.composerOperations + 1} : state),
  endComposerOperation: session => set(state => state.sessionVersion === session
    ? {composerOperations: Math.max(0, state.composerOperations - 1)} : state),
  beginDirectSend: (id, session) => {
    const state = get();
    if (state.sessionVersion !== session || state.currentChat?.id !== id || state.directDraftSends[id]) return false;
    set({ directDraftSends: { ...state.directDraftSends, [id]: true } });
    return true;
  },
  finishDirectSend: (id, session) => set(state => {
    if (state.sessionVersion !== session) return state;
    const directDraftSends = { ...state.directDraftSends };
    delete directDraftSends[id];
    return { directDraftSends };
  }),
  drafts: {},
  richDrafts:{},
  retries: {},
  setRetry: (id, value) => set(state => {
    const retries = { ...state.retries };
    if (value) retries[id] = value;
    else delete retries[id];
    return { retries };
  }),
  failedSends: {},

  // Текст сохраняется локально только после проверки аккаунта.
  saveDraft: (id, text, session) => set(state => {
    if (session !== state.sessionVersion || (id >= 0 && !state.chats.some(c => c.id === id) && (state.chatsLoaded || state.currentChat?.id !== id))) return state;
    if (state.me?.id) draftStorage.write(state.me.id,'chat',id,text);
    if ((state.drafts[id] || '') === text) return state;
    const drafts = { ...state.drafts };
    if (text) drafts[id] = text;
    else delete drafts[id];
    return { drafts };
  }),

  saveRichDraft:(id,input,session,active=true)=>set(state=>{
    if(session!==state.sessionVersion||(id>=0&&!state.chats.some(c=>c.id===id)&&(state.chatsLoaded||state.currentChat?.id!==id)))return state;
    const value=input===null?null:{...richDraft(input),...(active?{}:{active:false})};
    if(value&&state.richDrafts[id]?.rich_content&&canonicalStringify(value.rich_content)===canonicalStringify(state.richDrafts[id].rich_content)&&value.active===state.richDrafts[id].active)return state;
    if(state.me?.id)draftStorage.writeRich(state.me.id,'chat',id,value);
    const richDrafts={...state.richDrafts};
    if(value)richDrafts[id]=value;else delete richDrafts[id];
    return {richDrafts};
  }),

  queueFailed: (id, item, session) => set(state => {
    if (session !== state.sessionVersion || (id >= 0 && state.currentChat?.id !== id && !state.chats.some(c => c.id === id))) return state;
    return { failedSends: {
      ...state.failedSends, [id]: [...(state.failedSends[id] || []), item],
    } };
  }),

  dismissFailed: id => set(state => {
    const failedSends = { ...state.failedSends };
    if (failedSends[id]?.length > 1) failedSends[id] = failedSends[id].slice(1);
    else delete failedSends[id];
    return { failedSends };
  }),

  // ── UI / Helpers ──────────────────────────────────────
  activeTab: 'all',
  setActiveTab: (activeTab) => set({ activeTab }),

  replyTo: null,
  setReplyTo: (replyTo) => set(state => ({ replyTo: state.deletedIds.has(replyTo?.id) ? null : replyTo })),
  clearReplyTo: () => set({ replyTo: null }),

  // ── Custom Emojis ─────────────────────────────────────
  customEmojis: [],
  setCustomEmojis: (customEmojis) => set({ customEmojis }),

  // ── Input Ref ─────────────────────────────────────────
  inputRef: null,
  setInputRef: (inputRef) => set({ inputRef }),

  // ── Pending Media ─────────────────────────────────────
  pendingMedia: null,
  isUploading: false,
  setPendingMedia: (pendingMedia) => set({ pendingMedia }),
  setIsUploading: (isUploading) => set({ isUploading }),
  removePendingMedia: () => set({ pendingMedia: null, isUploading: false }),
});
