import useRichCapability from '../../../hooks/useRichCapability';
import { newRichRequest,postRichMessage,editRichMessage,richWriteError } from '../../../services/richMessages';
import { isFormattedMessage,blankRich,canonicalStringify,RICH_FORMAT } from '../../../utils/richContent';
import RichMessageContent from '../MessageItem/RichMessageContent';
import { displayMentions } from '../../../services/mentions';
import { draftStorage } from '../../../utils/draftStorage';
import FileAttachment from '../../FileAttachment';
import { Fragment, useCallback, useEffect, useRef, useState } from 'react';
import { tr, useLanguage } from '../../../i18n';
import { isTouchLayout, visibleViewport } from '../../../utils/viewport';
import useAppStore from '../../../store/useAppStore';
import MessageSenderAvatar from '../MessageSenderAvatar';
import { differentMessageDay, messageMentionsViewer, startsSenderGroup } from '../../../utils/chatPresentation';
import { checkUploadPolicy, uploadMedia } from '../../../services/api';
import { getThread, listThreads, setThreadFollow, markThreadRead } from '../../../services/threads';
import { newRequest, postMessage } from '../../../services/sendMessage';
import { deleteMessage, editMessageContent, copyMessageLink } from '../../../services/messages';
import { groupReactions, reactionPickerPosition, toggleReaction } from '../../../services/reactions';
import { usePrivateImage } from '../../../hooks/usePrivateImage';
import { useMessageSaved } from '../../../hooks/useMessageSaved';
import { useMessagePinned } from '../../../hooks/useMessagePinned';
import { useMentionComposer } from '../../../hooks/useMentionComposer';
import { useFormattingComposer } from '../../../hooks/useFormattingComposer';
import ComposerBox from '../MessageInput/ComposerBox';
import InlineMessageEditor from '../MessageInput/InlineMessageEditor';
import { formatMessageContent, splitCodeBlocks } from '../../../utils/messageContent';
import { fmtDateTime, fmtDay, fmtWorkspaceTime } from '../../../utils/format';
import CodeBlock from '../MessageItem/CodeBlock/CodeBlock';
import ReactionPicker from '../MessageItem/ReactionPicker/ReactionPicker';
import ActionMenu from '../../ActionMenu/ActionMenu';
import toast from 'react-hot-toast';
import styles from './ThreadPanel.module.css';

const EMPTY_DRAFT = Object.freeze({ content: '', media: null, retry: null });
const itemId = (item, root) => root == null ? item.root_id : item.id;
const nearBottom = box => box && box.clientHeight > 0 && box.scrollHeight - box.clientHeight - box.scrollTop < 48;

function ThreadMessage({ message, root = false, onDelete, onEdit, onReact, senderAvatars, showSender = true, compact = false }) {
  const archived = useAppStore(s => Boolean(s.currentChat?.archived));
  const chatId = useAppStore(s => s.currentChat?.id);
  const me = useAppStore(s => s.me);
  const customEmojis = useAppStore(s => s.customEmojis);
  const image = usePrivateImage(message?.attachment ? null : message?.media_url);
  const [picker, setPicker] = useState(null);
  const [actionsOpen, setActionsOpen] = useState(false);
  const [menuPosition, setMenuPosition] = useState({top:0,left:0});
  const [actionNonce, setActionNonce] = useState(0);
  const saveAction = useMessageSaved(chatId, message?.id, actionsOpen ? actionNonce : null);
  const pinAction = useMessagePinned(chatId,message?.id,actionsOpen && !archived ? actionNonce : null);
  const messageRef = useRef(null);
  const [reacting, setReacting] = useState(false);
  const [editing,setEditing] = useState(false);
  const [timeVisible,setTimeVisible] = useState(false);
  if (!message) return <div className={styles.deleted}>{tr('Исходное сообщение удалено')}</div>;
  const formatContent = (text, preview = false) => formatMessageContent(text, customEmojis, {
    preview, emoji: styles.emoji, mention: styles.mention,
    mentions: displayMentions(preview ? (message.reply_to || {}) : message),
  });
  const reactions = groupReactions(message.reactions || [], me?.id);
  async function handleReact(emoji) {
    setPicker(null);
    if (reacting) return;
    setReacting(true);
    try { await onReact(message, emoji); }
    finally { setReacting(false); }
  }
  const canEdit = !archived && !root && message.sender_id === me?.id;
  const canEditContent=canEdit&&(!isFormattedMessage(message)||(message.content_format===RICH_FORMAT&&message.rich_content&&message.content_revision));
  function openReaction(rect) {
    const viewport = visibleViewport();
    if (rect) setPicker(reactionPickerPosition(rect, viewport.width, viewport.height, viewport.top));
  }
  async function copy() {
    try { await navigator.clipboard.writeText(message.content || ''); toast.success(tr("Скопировано")); }
    catch { toast.error(tr("Не удалось скопировать")); }
  }
  const actions = [
    ...(compact && !archived ? [{key:'react', label:tr("Добавить реакцию"), icon:'☺', disabled:reacting, run:() => openReaction(menuPosition.anchor)}] : []),
    ...(message.content ? [{key:'copy', label:tr("Скопировать"), icon:'▢', run:copy}] : []),
    ...(chatId && message.id ? [{key:'link', label:tr("Скопировать ссылку"), icon:'↗', run:() => copyMessageLink(chatId, message.id)}, saveAction] : []),
    ...(!archived && message.id ? [pinAction] : []),
    ...(compact && canEdit ? [
      ...(canEditContent?[{key:'edit', label:tr("Редактировать"), icon:'✎', run:() => setEditing(true)}]:[]),
      {key:'delete', label:tr("Удалить"), icon:'⌫', danger:true, run:() => onDelete(message.id)},
    ] : []),
  ];
  function openActions(event) {
    const rect = event.currentTarget.getBoundingClientRect(), viewport = visibleViewport();
    setMenuPosition({
      top: Math.max(viewport.top + 8, Math.min(rect.bottom, viewport.top + viewport.height - actions.length * 42 - 12)),
      left: Math.max(8, Math.min(rect.left, viewport.width - 210)),
      anchor: messageRef.current?.getBoundingClientRect(),
    });
    setActionNonce(n => n + 1);
    setActionsOpen(true);
  }
  return <article ref={messageRef} className={`${styles.message} ${root ? styles.root : ''}`} data-thread-message-id={message.id} data-sender-group-start={String(showSender)} data-editing={String(editing && canEdit)}
    data-own={String(message.sender_id===me?.id)} data-mentioned={String(messageMentionsViewer(message,me?.id))}
    data-time-visible={String(timeVisible)} tabIndex={0} onClick={event=>{
      if(isTouchLayout() && !showSender && !event.target.closest?.('button,a,input,textarea,select,video,[contenteditable],[data-inline-editor]') && !window.getSelection()?.toString()) setTimeVisible(value=>!value);
    }}>
    <header>{showSender && <MessageSenderAvatar message={message} avatars={senderAvatars} className={styles.workspaceAvatar} />}
      {showSender && <strong>{message.sender_username || tr('Неизвестный')}{message.sender_is_bot && ' · '+tr('Бот')}</strong>}
      <time title={fmtDateTime(message.created_at)}>{fmtWorkspaceTime(message.created_at)}</time></header>
    {message.reply_to && <div className={styles.quote}>{message.reply_to.sender_username}: {(isFormattedMessage(message.reply_to)?message.reply_to.content:formatContent(message.reply_to.content, true)) || message.reply_to.attachment?.name || tr('Фото')}</div>}
    {message.attachment ? <FileAttachment attachment={message.attachment} inlineVideo posterOwner={message.sender_id===me?.id} /> : message.media_url && (image ? <img className={styles.image} src={image} alt={tr('Фото')} /> : <div className={styles.placeholder}>📷</div>)}
    {editing && canEditContent ? <InlineMessageEditor key={message.id} chatId={chatId} message={message}
      onSave={(content,original)=>onEdit(message,content,original)} onCancel={()=>setEditing(false)} /> : message.content && <div className={styles.content}>
      {isFormattedMessage(message)?<RichMessageContent {...{message,customEmojis}} emojiClass={styles.emoji} mentionClass={styles.mention}/>:splitCodeBlocks(message.content).map((part, i) => part.type === 'code'
        ? <CodeBlock key={i} lang={part.lang} code={part.content} />
        : <Fragment key={i}>{formatContent(part.content)}</Fragment>)}
    </div>}
    {!editing && compact && actions.length > 0 && <button type="button" className={styles.compactActions} aria-label={tr("Действия с сообщением")}
      aria-haspopup="dialog" aria-expanded={actionsOpen} onClick={openActions}>⋯</button>}
    {(reactions.length > 0 || !compact) && <footer className={styles.messageActions}>
      {reactions.map(({emoji, count, mine, customUrl}) => {
        const url = customEmojis.find(item => `:${item.shortcode}:` === emoji)?.url || customUrl;
        return <button type="button" key={emoji} className={mine ? styles.reacted : ''} aria-pressed={mine}
          disabled={reacting || archived} title={tr(mine ? 'Снять реакцию {}' : 'Добавить реакцию {}', emoji)}
          onClick={() => handleReact(emoji)}>{url ? <img src={url} alt={emoji} className={styles.emoji} /> : emoji} {count}</button>;
      })}
      {!compact && !archived && <button type="button" title={tr('Добавить реакцию')} aria-label={tr('Добавить реакцию')} disabled={reacting}
        onClick={event => openReaction(event.currentTarget.getBoundingClientRect())}>+</button>}
      {!compact && actions.length > 0 && <button type="button" aria-label={tr("Действия с сообщением")} aria-haspopup="dialog" aria-expanded={actionsOpen} onClick={openActions}>⋯</button>}
      {!editing && !compact && canEdit && <>
        {canEditContent&&<button onClick={() => setEditing(true)}>{tr('Редактировать')}</button>}
        <button onClick={() => onDelete(message.id)}>{tr('Удалить')}</button>
      </>}
    </footer>}
    {actionsOpen && actions.length > 0 && <ActionMenu compact={compact} position={menuPosition} title={tr("Действия с сообщением")} actions={actions} onClose={() => setActionsOpen(false)} />}
    {picker && !archived && <ReactionPicker position={picker} onReact={handleReact} onClose={() => setPicker(null)} />}
  </article>;
}

export default function ThreadPanel({ chatId, senderAvatars, initialRootId, initialMessageId, compact = false, onClose }) {
  useLanguage();
  const archived = useAppStore(s => Boolean(s.currentChat?.archived));
  const peerInactive = useAppStore(s => s.currentChat?.peer_active === false);
  const writeDisabled = archived || peerInactive;
  const [rootId, setRootId] = useState(initialRootId ?? null);
  const [data, setData] = useState(null);
  const [loading, setLoading] = useState(true);
  const [error, setError] = useState('');
  const [followBusy, setFollowBusy] = useState(false);
  const [busy, setBusy] = useState(false);
  const [uploading, setUploading] = useState(false);
  const snapshot = useRef(null);
  const request = useRef(null);
  const scroll = useRef(null);
  const pinnedToTail = useRef(true);
  const scrollAdjust = useRef(null);
  const requestedTarget = useRef(initialMessageId ?? null);
  const mounted = useRef(false);
  const readInFlight = useRef(false);
  const composerRef = useRef(null);
  const chatVersion = useAppStore(s => s.chatVersion);
  const sessionVersion = useAppStore(s => s.sessionVersion);
  const revision = useAppStore(s => s.threadRevision);
  const scopedRevision = useAppStore(s => rootId == null ? s.threadDirectoryRevision : (s.threadRootRevisions.get(rootId) || 0));
  const key = rootId == null ? 'directory' : String(rootId);
  const draftKey = `${chatId}:${key}`;
  const draft = useAppStore(s => s.threadDrafts[draftKey] || EMPTY_DRAFT);
  const richDraft=useAppStore(s=>s.richThreadDrafts[draftKey]);
  const richEnabled=useRichCapability();
  const saveRich=(doc,active=true)=>useAppStore.getState().saveRichThreadDraft(draftKey,doc,sessionVersion,active);
  const activeRich=richDraft&&richDraft.active!==false;

  const preview = usePrivateImage(draft.media?.url);
  const saveDraft = patch => useAppStore.getState().saveThreadDraft(draftKey, patch, sessionVersion);
  const mention = useMentionComposer(chatId, draftKey, composerRef, value => saveDraft({content:value}));
  const format = useFormattingComposer({ inputRef:composerRef, disabled:busy || uploading || rootId == null,
    isCurrent:() => { const live = useAppStore.getState(); return live.sessionVersion === sessionVersion && live.chatVersion === chatVersion; },
    onChange:value => { saveDraft({content:value}); mention.close(); },
    onLimit:error => toast.error(tr(error?.code==='mention_limit'?'В форматированном сообщении не более 256 упоминаний.':'В сообщении больше 32 768 символов')),
  });
  const liveData = data?.key === key ? data : null;

  const load = useCallback(async (more = false) => {
    const old = snapshot.current?.key === key ? snapshot.current : null;
    if (more && (!old?.cursor || request.current)) return;
    request.current?.abort();
    const controller = new AbortController();
    request.current = controller;
    setLoading(true);
    setError('');
    const box = scroll.current;
    const follow = rootId != null && (!old || nearBottom(box));
    const restoreTop = more && box ? { height: box.scrollHeight, top: box.scrollTop } : null;
    const fetch = cursor => rootId == null ? listThreads(chatId, cursor, controller.signal) : getThread(chatId, rootId, cursor, controller.signal);
    try {
      let cursor = more ? old.cursor : null;
      let root = old?.root ?? null, count = old?.count ?? 0, following = old?.following ?? false, readThrough = old?.readThrough ?? null, readTracked = old?.readTracked ?? false;
      const entries = new Map((more ? old.items : []).map(item => [itemId(item, rootId), item]));
      const oldest = !more && old?.items.length ? itemId(old.items.at(-1), rootId) : rootId != null && !more ? requestedTarget.current : null;
      do {
        const page = await fetch(cursor);
        if (controller.signal.aborted || request.current !== controller || useAppStore.getState().chatVersion !== chatVersion) return;
        if (rootId != null) { root = page.root; count = page.reply_count; following = Boolean(page.following); readThrough = page.read_through ?? null; readTracked = page.read_tracked ?? following; }
        for (const item of (rootId == null ? page.threads : page.messages)) entries.set(itemId(item, rootId), item);
        cursor = page.next_cursor ?? null;
      } while (!more && cursor != null && oldest != null && cursor > oldest);
      const result = { key, root, count, following, readThrough, readTracked, cursor, items: [...entries.values()].sort((a,b) => itemId(b, rootId) - itemId(a, rootId)) };
      if (rootId != null && !more && requestedTarget.current != null) {
        if (entries.has(requestedTarget.current) || root?.id === requestedTarget.current) scrollAdjust.current = {target:requestedTarget.current};
        else { toast.error(tr('Сообщение недоступно')); scrollAdjust.current = follow ? 'tail' : null; }
        requestedTarget.current = null;
      } else scrollAdjust.current = follow && !more ? 'tail' : restoreTop;
      snapshot.current = result;
      setData(result);
    } catch (e) {
      if (!controller.signal.aborted && request.current === controller) {
        if ([403, 404].includes(e.status)) { snapshot.current = null; setData(null); }
        setError(e.message);
      }
    } finally {
      if (request.current === controller) { request.current = null; setLoading(false); }
    }
  }, [chatId, rootId, key, chatVersion]);

  useEffect(() => {
    mounted.current = true;
    return () => { mounted.current = false; request.current?.abort(); request.current = null; };
  }, []);
  useEffect(() => {
    const timer = setTimeout(() => load(), 120);
    return () => { clearTimeout(timer); request.current?.abort(); request.current = null; };
  }, [load, revision, scopedRevision]);
  useEffect(() => {
    const box = scroll.current, adjust = scrollAdjust.current;
    if (!box || !adjust) return;
    const frame = requestAnimationFrame(() => {
      if (adjust === 'tail') { pinnedToTail.current = true; box.scrollTop = box.scrollHeight; }
      else if (adjust.target != null) {
        pinnedToTail.current = false;
        box.querySelector(`[data-thread-message-id="${adjust.target}"]`)?.scrollIntoView({block:'center'});
      }
      else box.scrollTop = adjust.top + (box.scrollHeight - adjust.height);
      scrollAdjust.current = null;
    });
    return () => cancelAnimationFrame(frame);
  }, [data]);

  useEffect(() => {
    const box = scroll.current;
    if (!box || rootId == null) return;
    const observer = new ResizeObserver(() => {
      if (pinnedToTail.current) box.scrollTop = box.scrollHeight;
    });
    observer.observe(box);
    return () => observer.disconnect();
  }, [rootId]);

  const adminCovered = useAppStore(s => s.adminWorkspaceOpen);
  const markRead = useCallback(async () => {
    const latest = liveData?.items[0]?.id;
    const state = useAppStore.getState();
    if (rootId == null || !latest || !liveData?.readTracked || latest <= (liveData.readThrough || 0) ||
        document.hidden || adminCovered || state.adminWorkspaceOpen || !nearBottom(scroll.current) || state.chatVersion !== chatVersion || readInFlight.current) return;
    readInFlight.current = true;
    try {
      const receipt = await markThreadRead(chatId, rootId, latest);
      if (mounted.current && useAppStore.getState().chatVersion === chatVersion && snapshot.current?.key === key) {
        const update = previous => previous?.key === key ? {...previous, following: receipt.following,
          readThrough: Math.max(previous.readThrough || 0, receipt.read_through || 0)} : previous;
        snapshot.current = update(snapshot.current);
        setData(update);
        useAppStore.getState().refreshThreadInbox();
      }
    } catch { /* Retry on the next visible scroll/focus/reload. */ }
    finally { readInFlight.current = false; }
  }, [chatId, rootId, key, chatVersion, liveData, adminCovered]);
  useEffect(() => {
    const timer = setTimeout(markRead, 250);
    document.addEventListener('visibilitychange', markRead);
    window.addEventListener('focus', markRead);
    return () => { clearTimeout(timer); document.removeEventListener('visibilitychange', markRead); window.removeEventListener('focus', markRead); };
  }, [markRead]);
  useEffect(() => {
    const close = e => { if (e.key === 'Escape' && !e.defaultPrevented) onClose(); };
    document.addEventListener('keydown', close);
    return () => document.removeEventListener('keydown', close);
  }, [onClose]);

  async function toggleFollow() {
    if (rootId == null || !liveData || followBusy) return;
    const following = !liveData.following;
    setFollowBusy(true);
    try {
      await setThreadFollow(chatId, rootId, following);
      if (mounted.current && useAppStore.getState().chatVersion === chatVersion) {
        if (snapshot.current?.key === key) snapshot.current = {...snapshot.current, following};
        setData(previous => previous?.key === key ? {...previous, following} : previous);
        useAppStore.getState().refreshThreads(rootId);
        useAppStore.getState().refreshThreadInbox();
      }
    } catch (e) { if (mounted.current) toast.error(e.message); }
    finally { if (mounted.current) setFollowBusy(false); }
  }

  async function send() {
    const rich=composerRef.current?.rich?composerRef.current.getSnapshot():null;
    if(activeRich&&!rich)return;
    if(rich&&!richEnabled)return toast.error(tr('Отправка форматированных сообщений пока недоступна на сервере.'));
    const content = rich?rich.content:(draft.content?.trim() || '');
    if (writeDisabled || busy || uploading || rootId == null || (!content.trim() && !draft.media)) return;
    if ([...content].length > 32768) return toast.error(tr('В сообщении больше 32 768 символов'));
    const request = rich?newRichRequest(rich.rich_content,draft.media?.id??null,null,draft.retry,rootId):newRequest(content, draft.media?.id ?? null, null, draft.retry, rootId);
    saveDraft({ retry: request });
    // An unconfirmed send keeps its retry state in memory only. Do not turn
    // an in-flight reply into a duplicate after a browser restart.
    if(rich)draftStorage.writeRich(useAppStore.getState().me?.id,'thread',draftKey,null);
    else draftStorage.write(useAppStore.getState().me?.id,'thread',draftKey,'');
    setBusy(true);
    useAppStore.getState().beginComposerOperation(sessionVersion);
    try {
      const msg = rich?await postRichMessage(chatId,request):await postMessage(chatId, content, draft.media?.id ?? null, null, request.client_id, rootId);
      const state = useAppStore.getState();
      if (state.sessionVersion !== sessionVersion) return;
      const latest = state.threadDrafts[draftKey] || EMPTY_DRAFT;
      // Preserve text typed while the previous reply is awaiting confirmation.
      // Its successfully sent attachment/retry must not leak into the next reply.
      if(rich){
        const currentRich=state.richThreadDrafts[draftKey];
        if(currentRich?.rich_content&&canonicalStringify(currentRich.rich_content)===canonicalStringify(rich.rich_content)&&latest.media?.id===draft.media?.id){
          state.saveRichThreadDraft(draftKey,blankRich(),sessionVersion,currentRich.active!==false);
        }
        state.saveThreadDraft(draftKey,{retry:null,media:latest.media?.id===draft.media?.id?null:latest.media},sessionVersion);
      }else if ((latest.content || '') === (draft.content || '') && latest.media?.id === draft.media?.id) {
        state.clearThreadDraft(draftKey, sessionVersion);
      } else {
        state.saveThreadDraft(draftKey, {content:latest.content || '', retry:null,
          media:latest.media?.id === draft.media?.id ? null : latest.media}, sessionVersion);
      }
      mention.close();
      state.updateChatLastMessage(chatId, msg.content || (msg.attachment ? '📎 ' + msg.attachment.name : tr('🖼 Фотография')), msg.created_at, msg.id, msg.sender_id, rootId);
      if (state.chatVersion === chatVersion) state.refreshThreads(rootId);
    } catch (e) {
      const state=useAppStore.getState();
      if(rich&&e.status>=400&&e.status<500&&state.sessionVersion===sessionVersion&&state.richThreadDrafts[draftKey]?.rich_content)
        draftStorage.writeRich(state.me?.id,'thread',draftKey,state.richThreadDrafts[draftKey]);
      if(mounted.current)toast.error(rich&&richWriteError(e)?tr(richWriteError(e)):e.message);
    }
    finally { useAppStore.getState().endComposerOperation(sessionVersion); if (mounted.current) setBusy(false); }
  }

  async function attach(file) {
    if (writeDisabled || !file || uploading || busy) return;
    setUploading(true);
    useAppStore.getState().beginComposerOperation(sessionVersion);
    try {
      const policy = await checkUploadPolicy(file);
      const state = useAppStore.getState();
      if (!mounted.current || state.sessionVersion !== sessionVersion || state.chatVersion !== chatVersion) return;
      const media = await uploadMedia(file, policy, () => {
        const live = useAppStore.getState();
        return mounted.current && live.sessionVersion === sessionVersion && live.chatVersion === chatVersion;
      });
      saveDraft({ media, retry: null });
    } catch (e) { if (mounted.current) toast.error(e.message); }
    finally { useAppStore.getState().endComposerOperation(sessionVersion); if (mounted.current) setUploading(false); }
  }

  async function mutate(action) {
    try {
      const result = await action();
      if (result !== null && useAppStore.getState().chatVersion === chatVersion) useAppStore.getState().refreshThreads(rootId);
    } catch (e) { if (mounted.current) toast.error(e.message); }
  }
  async function edit(msg,content,original) {
    const live=snapshot.current?.key===key && snapshot.current.items.find(item=>item.id===msg.id);
    if(!live || (original?.content_revision?live.content_revision!==original.content_revision:(live.content || '')!==original)) throw new Error(tr('Сообщение уже изменилось. Отмените и откройте его заново.'));
    if(original?.content_revision)await editRichMessage(chatId,msg.id,content.rich_content,original.content_revision);
    else await editMessageContent(chatId,msg.id,content,original);
    const state=useAppStore.getState();
    if(state.sessionVersion===sessionVersion && state.chatVersion===chatVersion) state.refreshThreads(rootId);
  }
  function remove(id) {
    if (confirm(tr('Удалить сообщение?'))) mutate(async()=>{ await deleteMessage(chatId,id); return true; });
  }
  async function react(message, emoji) {
    try {
      await toggleReaction(chatId, message.id, emoji, message.reactions || [], useAppStore.getState().me?.id);
      if (useAppStore.getState().chatVersion === chatVersion) await load();
    } catch (e) { if (mounted.current) toast.error(e.message); }
  }

  return <section className={styles.panel} aria-label={tr('Треды')} onTouchStart={e => e.stopPropagation()} onTouchEnd={e => e.stopPropagation()}
    onDragEnter={e => e.stopPropagation()} onDragOver={e => e.stopPropagation()} onDragLeave={e => e.stopPropagation()} onDrop={e => { e.preventDefault(); e.stopPropagation(); }}>
    <header className={styles.header}>
      {rootId != null && <button title={tr('К списку тредов')} aria-label={tr('К списку тредов')} onClick={() => setRootId(null)}>‹</button>}
      <h2>{tr(rootId == null ? 'Треды' : 'Тред')}</h2>
      {rootId != null && <span className={styles.hint}>{tr('Ответов: {}', liveData?.count || 0)}</span>}
      {rootId != null && liveData && <button type="button" aria-pressed={liveData.following}
        aria-label={tr(liveData.following ? 'Отписаться от треда' : 'Подписаться на тред')}
        title={tr(liveData.following ? 'Отписаться от треда' : 'Подписаться на тред')}
        onClick={toggleFollow} disabled={followBusy}>{liveData.following ? '★' : '☆'}</button>}
      <button title={tr('Закрыть треды')} aria-label={tr('Закрыть треды')} onClick={onClose}>✕</button>
    </header>
    <div ref={scroll} className={styles.scroll} onScroll={() => { pinnedToTail.current = nearBottom(scroll.current); markRead(); }} aria-busy={loading}>
      {error && <div role="alert" className={styles.error}>{error}<button onClick={() => load()}>{tr('Повторить')}</button></div>}
      {rootId == null ? <>
        {liveData?.items.map(thread => <button key={thread.root_id} className={styles.threadRow} onClick={() => setRootId(thread.root_id)}>
          <strong>{thread.root ? thread.root.content || thread.root.attachment?.name || tr('Фото') : tr('Исходное сообщение удалено')}</strong>
          <span>{tr('Ответов: {}', thread.reply_count)} · {thread.last_reply.sender_username || ''}{thread.following && ' · ' + tr('Вы подписаны')}</span>
          <small>{thread.last_reply.content || thread.last_reply.attachment?.name || tr('Фото')}</small>
        </button>)}
        {!loading && !error && !liveData?.items.length && <div className={styles.empty}>{tr('Тредов пока нет')}</div>}
        {liveData?.cursor != null && <button className={styles.more} onClick={() => load(true)} disabled={loading}>{tr('Ещё треды')}</button>}
      </> : liveData && <>
        <ThreadMessage root compact={compact} message={liveData.root} senderAvatars={senderAvatars} onReact={react} />
        {liveData.cursor != null && <button className={styles.more} onClick={() => load(true)} disabled={loading}>{tr('Показать предыдущие сообщения')}</button>}
        {[...liveData.items].reverse().map((msg,index,rows) => <Fragment key={msg.id}>
          {differentMessageDay(rows[index-1],msg) && <div className={styles.dayDivider}>{fmtDay(msg.created_at)}</div>}
          <ThreadMessage compact={compact} message={msg} showSender={startsSenderGroup(rows[index-1],msg)} senderAvatars={senderAvatars} onEdit={edit} onDelete={remove} onReact={react} />
        </Fragment>)}
      </>}
      {loading && <div className={styles.empty}>{tr('Загрузка…')}</div>}
    </div>
    {rootId != null && writeDisabled && <div className={styles.empty}>{tr(peerInactive ? "Аккаунт деактивирован. Отправка недоступна." : "Чат архивирован. Доступно только чтение.")}</div>}
    {!writeDisabled && rootId != null && (!error || liveData) &&
      <ComposerBox key={draftKey} scope="thread" inputRef={composerRef} mention={mention} format={format}
        value={draft.content || ''} placeholder={tr('Ответ в треде')}
        richOptions={{draft:richDraft,enabled:richEnabled,legacyContent:draft.content||'',onChange:saveRich,onSwitch:active=>saveRich(richDraft.rich_content,active),onDiscard:()=>saveRich(null)}}
        sendDisabled={busy || uploading || (activeRich?(!richEnabled||(!richDraft.content?.trim()&&!draft.media)):(!draft.content?.trim() && !draft.media))}
        attachmentDisabled={uploading || busy} uploading={uploading}
        pendingMedia={draft.media ? {...draft.media,previewUrl:preview} : null}
        onRemoveMedia={()=>saveDraft({media:null,retry:null})}
        onChange={content=>saveDraft({content})} onSend={send} onFile={attach} onDropFile={attach}>
        {richDraft&&draft.content&&<p role="status">{tr('Форматированный черновик и Markdown-черновик сохранены отдельно.')}</p>}
        {activeRich&&!richEnabled&&<p role="status">{tr('Отправка форматированных сообщений пока недоступна на сервере.')}</p>}
      </ComposerBox>}
  </section>;
}
