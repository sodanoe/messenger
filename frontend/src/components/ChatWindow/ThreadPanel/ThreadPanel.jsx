import useRichCapability from '../../../hooks/useRichCapability';
import { pendingRichDraft } from '../../../utils/composerInput';
import { richMediaReferencesValid,newRichRequest,postRichMessage,editRichMessage,richWriteError } from '../../../services/richMessages';
import { isFormattedMessage,blankRich,canonicalStringify,RICH_FORMAT } from '../../../utils/richContent';
import RichMessageContent from '../MessageItem/RichMessageContent';
import { displayMentions } from '../../../services/mentions';
import { draftStorage } from '../../../utils/draftStorage';
import FileAttachment from '../../FileAttachment';
import { Fragment, useCallback, useEffect, useLayoutEffect, useRef, useState } from 'react';
import { tr, useLanguage } from '../../../i18n';
import { isTouchLayout, visibleViewport } from '../../../utils/viewport';
import useAppStore from '../../../store/useAppStore';
import MessageSenderAvatar from '../MessageSenderAvatar';
import { differentMessageDay, messageMentionsViewer, startsSenderGroup } from '../../../utils/chatPresentation';
import {uploadMediaBatch} from '../../../services/uploadMediaBatch';
import {mediaReference,samePendingMedia,removeMediaItem} from '../../../utils/pendingMedia';
import { getThread, listThreads, setThreadFollow, markThreadRead } from '../../../services/threads';
import { newRequest, postMessage } from '../../../services/sendMessage';
import { deleteMessage, editMessageContent, copyMessageLink } from '../../../services/messages';
import { groupReactions, reactionPickerPosition, toggleReaction } from '../../../services/reactions';
import AlbumPhotos from '../MessageItem/AlbumPhotos';
import HistoryLoadEdge from '../../HistoryLoadEdge';
import { useAutoHistoryEdge } from '../../../hooks/useAutoHistoryEdge';
import { boundedScrollTop,historyAnchorTarget,historyWasClamped,visibleHistoryAnchor } from '../../../utils/visibleHistoryAnchor';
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
const THREAD_ROW='[data-thread-message-id]';
const THREAD_REPLY='[data-thread-message-id][data-thread-reply="true"]';
const threadRowSelector=id=>'[data-thread-message-id="'+id+'"]';

function ThreadMessage({ message, root = false, onDelete, onEdit, onReact, senderAvatars, showSender = true, compact = false }) {
  const archived = useAppStore(s => Boolean(s.currentChat?.archived));
  const chatId = useAppStore(s => s.currentChat?.id);
  const me = useAppStore(s => s.me);
  const customEmojis = useAppStore(s => s.customEmojis);
  const [lightboxUrl,setLightboxUrl]=useState(null);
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
  return <article ref={messageRef} className={`${styles.message} ${root ? styles.root : ''}`} data-thread-message-id={message.id} data-thread-reply={String(!root)} data-sender-group-start={String(showSender)} data-editing={String(editing && canEdit)}
    data-own={String(message.sender_id===me?.id)} data-mentioned={String(messageMentionsViewer(message,me?.id))}
    data-time-visible={String(timeVisible)} tabIndex={0} onClick={event=>{
      if(isTouchLayout() && !showSender && !event.target.closest?.('button,a,input,textarea,select,video,[contenteditable],[data-inline-editor]') && !window.getSelection()?.toString()) setTimeVisible(value=>!value);
    }}>
    <header>{showSender && <MessageSenderAvatar message={message} avatars={senderAvatars} className={styles.workspaceAvatar} />}
      {showSender && <strong>{message.sender_username || tr('Неизвестный')}{message.sender_is_bot && ' · '+tr('Бот')}</strong>}
      <time title={fmtDateTime(message.created_at)}>{fmtWorkspaceTime(message.created_at)}</time></header>
    {message.reply_to && <div className={styles.quote}>{message.reply_to.sender_username}: {(isFormattedMessage(message.reply_to)?message.reply_to.content:formatContent(message.reply_to.content, true)) || message.reply_to.attachment?.name || tr('Фото')}</div>}
    {message.attachment ? <FileAttachment attachment={message.attachment} inlineVideo posterOwner={message.sender_id===me?.id} /> : <AlbumPhotos message={message} onOpen={setLightboxUrl} singlePhotoProps={{alt:tr("Фото"),className:undefined,imageClassName:styles.image,placeholderClassName:styles.placeholder}}/>}
    {editing && canEditContent ? <InlineMessageEditor key={message.id} chatId={chatId} message={message}
      onSave={(content,original)=>onEdit(message,content,original)} onCancel={()=>setEditing(false)} /> : message.content && <div className={styles.content}>
      {isFormattedMessage(message)?<RichMessageContent {...{message,customEmojis}} emojiClass={styles.emoji} mentionClass={styles.mention} onOpenImage={setLightboxUrl}/>:splitCodeBlocks(message.content).map((part, i) => part.type === 'code'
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
    {lightboxUrl&&<div role="dialog" aria-modal="true" style={{position:"fixed",inset:0,zIndex:10000,background:"#000d",display:"grid",placeItems:"center"}} onClick={()=>setLightboxUrl(null)}><button type="button" aria-label={tr("Закрыть")} style={{position:"absolute",top:20,right:20}} onClick={()=>setLightboxUrl(null)}>✕</button><img src={lightboxUrl} alt={tr("Фото")} style={{maxWidth:"95vw",maxHeight:"95vh"}} onClick={event=>event.stopPropagation()}/></div>}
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
  const threadAnchor=useRef(null);
  const threadApplied=useRef(null);
  const threadObserved=useRef(null);
  const intentUntil=useRef(0);
  const threadDragging=useRef(false);
  const edgeRef=useRef(null);
  const failedOlder=useRef(null);
  const refreshScheduled=useRef(false);
  const [olderPaging,setOlderPaging]=useState(null);
  const hasThreadIntent=useCallback(()=>threadDragging.current||performance.now()<=intentUntil.current,[]);
  const noteThreadIntent=useCallback(()=>{intentUntil.current=performance.now()+1500;},[]);
  const applyThreadTop=useCallback((box,target)=>{
    const bounded=boundedScrollTop(box,target);
    if(Math.abs(box.scrollTop-bounded)<0.5)return;
    const old=box.scrollTop;
    box.scrollTop=bounded;
    if(old!==box.scrollTop){threadApplied.current=box.scrollTop;threadObserved.current=box.scrollTop;}
  },[]);
  const restoreThreadAnchor=useCallback((box,anchor)=>{
    if(!anchor||!box)return;
    const clamped=historyWasClamped(box,threadObserved.current);
    if(!clamped&&hasThreadIntent()&&threadObserved.current!==null&&Math.abs(box.scrollTop-threadObserved.current)>1)return;
    if(clamped)threadObserved.current=box.scrollTop;
    const target=historyAnchorTarget(box,threadRowSelector,anchor);
    if(target!=null){
      applyThreadTop(box,target);
      if(Math.abs(target-boundedScrollTop(box,target))>0.5)threadAnchor.current=visibleHistoryAnchor(box,THREAD_ROW,'threadMessageId');
    }
  },[applyThreadTop,hasThreadIntent]);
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
  const richDraft=useAppStore(s=>pendingRichDraft(s.richThreadDrafts[draftKey]));
  const richEnabled=useRichCapability();
  const saveRich=(doc,active=true)=>useAppStore.getState().saveRichThreadDraft(draftKey,doc,sessionVersion,active);
  const activeRich=richDraft&&richDraft.active!==false;

  const uploadLock=useRef(false);
  const sendLock=useRef(false);
  const saveDraft = patch => useAppStore.getState().saveThreadDraft(draftKey, patch, sessionVersion);
  const mention = useMentionComposer(chatId, draftKey, composerRef, value => saveDraft({content:value}));
  const format = useFormattingComposer({ inputRef:composerRef, disabled:busy || uploading || rootId == null,
    isCurrent:() => { const live = useAppStore.getState(); return live.sessionVersion === sessionVersion && live.chatVersion === chatVersion; },
    onChange:value => { saveDraft({content:value}); mention.close(); },
    onLimit:error => toast.error(tr(error?.code==='mention_limit'?'В форматированном сообщении не более 256 упоминаний.':'В сообщении больше 32 768 символов')),
  });
  const liveData = data?.key === key ? data : null;

  const load = useCallback(async (more = false,manual=false) => {
    const old = snapshot.current?.key === key ? snapshot.current : null;
    const older=more&&rootId!=null;
    if (more && (!old?.cursor || request.current || refreshScheduled.current ||
      (older&&!manual&&failedOlder.current?.key===key&&failedOlder.current.cursor===old.cursor))) return;
    request.current?.abort();
    const controller = new AbortController();
    request.current = controller;
    setLoading(true);
    if(older)setOlderPaging({key,cursor:old.cursor,busy:true,error:false});
    else {
      setError('');
      // A revision refresh may supersede an in-flight older-page request.
      setOlderPaging(previous=>previous?.busy?{...previous,busy:false}:previous);
    }
    const fetch = cursor => rootId == null ? listThreads(chatId, cursor, controller.signal) : getThread(chatId, rootId, cursor, controller.signal);
    try {
      let cursor = more ? old.cursor : null;
      let root = old?.root ?? null, count = old?.count ?? 0, following = old?.following ?? false, readThrough = old?.readThrough ?? null, readTracked = old?.readTracked ?? false;
      const entries = new Map((more ? old.items : []).map(item => [itemId(item, rootId), item]));
      const oldest = !more && old?.items.length ? itemId(old.items.at(-1), rootId) : rootId != null && !more ? requestedTarget.current : null;
      do {
        const page = await fetch(cursor);
        if (controller.signal.aborted || request.current !== controller || useAppStore.getState().chatVersion !== chatVersion) return;
        if(page.next_cursor!=null&&(!Number.isSafeInteger(page.next_cursor)||page.next_cursor<=0||
          (cursor!=null&&page.next_cursor>=cursor)))throw new Error(tr('Не удалось загрузить историю'));
        if (rootId != null) { root = page.root; count = page.reply_count; following = Boolean(page.following); readThrough = page.read_through ?? null; readTracked = page.read_tracked ?? following; }
        for (const item of (rootId == null ? page.threads : page.messages)) entries.set(itemId(item, rootId), item);
        cursor = page.next_cursor ?? null;
      } while (!more && cursor != null && oldest != null && cursor > oldest);
      const result = { key, root, count, following, readThrough, readTracked, cursor, items: [...entries.values()].sort((a,b) => itemId(b, rootId) - itemId(a, rootId)) };
      // Capture immediately before the new DOM commits, not before waiting
      // for a network response. Native scrolling and photo sizes may change.
      const box=scroll.current;
      const follow=rootId!=null&&(!old||(pinnedToTail.current&&nearBottom(box)&&
        (!more||(!hasThreadIntent()&&box.scrollHeight-box.clientHeight<=1))));
      if (rootId != null && !more && requestedTarget.current != null) {
        if (entries.has(requestedTarget.current) || root?.id === requestedTarget.current) scrollAdjust.current = {target:requestedTarget.current};
        else { toast.error(tr('Сообщение недоступно')); scrollAdjust.current = follow ? 'tail' : null; }
        requestedTarget.current = null;
      } else if(rootId!=null){
        const anchor=box&&(more?visibleHistoryAnchor(box,THREAD_REPLY,'threadMessageId'):null)||
          visibleHistoryAnchor(box,THREAD_ROW,'threadMessageId');
        scrollAdjust.current=follow?'tail':anchor?{anchor}:null;
        if(!old){threadAnchor.current=null;threadApplied.current=null;threadObserved.current=null;}
        else if(box)threadObserved.current=box.scrollTop;
      }else scrollAdjust.current=more&&box?{height:box.scrollHeight,top:box.scrollTop}:null;
      if(older)failedOlder.current=null;
      snapshot.current = result;
      setData(result);
    } catch (e) {
      if (!controller.signal.aborted && request.current === controller) {
        if ([403, 404].includes(e.status)) { snapshot.current = null; setData(null); setError(e.message); }
        else if(older){
          failedOlder.current={key,cursor:old.cursor};
          setOlderPaging({key,cursor:old.cursor,busy:false,error:true});
        }else setError(e.message);
      }
    } finally {
      if (request.current === controller) {
        request.current = null; setLoading(false);
        if(older)setOlderPaging(previous=>previous?.key===key&&previous.cursor===old.cursor?{...previous,busy:false}:previous);
      }
    }
  }, [chatId, rootId, key, chatVersion,hasThreadIntent]);

  useEffect(() => {
    mounted.current = true;
    return () => { mounted.current = false; request.current?.abort(); request.current = null; };
  }, []);
  useEffect(() => {
    refreshScheduled.current=true;
    const timer = setTimeout(() => {refreshScheduled.current=false;load();}, 120);
    return () => { clearTimeout(timer);refreshScheduled.current=false;request.current?.abort();request.current=null; };
  }, [load, revision, scopedRevision]);
  useEffect(()=>{
    function endDrag(){if(threadDragging.current){threadDragging.current=false;noteThreadIntent();}}
    window.addEventListener('pointerup',endDrag,true);
    window.addEventListener('pointercancel',endDrag,true);
    window.addEventListener('blur',endDrag);
    return ()=>{
      window.removeEventListener('pointerup',endDrag,true);
      window.removeEventListener('pointercancel',endDrag,true);
      window.removeEventListener('blur',endDrag);
    };
  },[noteThreadIntent]);
  useLayoutEffect(() => {
    const box = scroll.current, adjust = scrollAdjust.current;
    if (!box || !adjust) return;
    scrollAdjust.current=null;
    if (adjust === 'tail') {
      pinnedToTail.current=true;threadAnchor.current=null;
      applyThreadTop(box,box.scrollHeight);
    }else if (adjust.target != null) {
      pinnedToTail.current=false;
      const row=box.querySelector(threadRowSelector(adjust.target));
      if(row){
        const rect=row.getBoundingClientRect();
        applyThreadTop(box,box.scrollTop+rect.top-box.getBoundingClientRect().top-box.clientTop-(box.clientHeight-rect.height)/2);
      }
      threadAnchor.current=visibleHistoryAnchor(box,THREAD_ROW,'threadMessageId');
    }else if(adjust.anchor){
      pinnedToTail.current=false;threadAnchor.current=adjust.anchor;
      restoreThreadAnchor(box,adjust.anchor);
    }else applyThreadTop(box,adjust.top+(box.scrollHeight-adjust.height));
  }, [data,applyThreadTop,restoreThreadAnchor]);

  useLayoutEffect(() => {
    const box = scroll.current;
    if (!box || rootId == null || !liveData) return;
    // The container itself often retains the same height when a photo
    // decodes. Observe its visible content rows as well and compensate
    // before paint using the last actual viewport anchor.
    const observer = new ResizeObserver(() => {
      if(pinnedToTail.current){
        if(!hasThreadIntent()||box.scrollHeight-box.clientHeight-box.scrollTop<=0.5)applyThreadTop(box,box.scrollHeight);
      }else restoreThreadAnchor(box,threadAnchor.current);
    });
    observer.observe(box);
    for(const child of box.children)observer.observe(child);
    return () => observer.disconnect();
  }, [rootId,liveData,applyThreadTop,restoreThreadAnchor,hasThreadIntent]);

  const loadEarlier=useCallback(()=>load(true),[load]);
  const canLoadEarlier=useCallback(box=>{
    if(box.scrollHeight-box.clientHeight<=1)return true;
    const first=box.querySelector(THREAD_REPLY);
    // Don't automatically page all replies while a tall root alone occupies
    // the viewport. Wait until the user can actually reach the reply history.
    return Boolean(first&&first.getBoundingClientRect().top<box.getBoundingClientRect().bottom+1);
  },[]);
  const probeEarlier=useAutoHistoryEdge({boxRef:scroll,edgeRef,
    enabled:Boolean(rootId!=null&&liveData?.cursor&&!loading&&!error),onLoad:loadEarlier,canLoad:canLoadEarlier});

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
  function handleThreadScroll(event){
    const box=event.currentTarget,expected=threadApplied.current;
    threadApplied.current=null;
    if(rootId!=null&&!pinnedToTail.current&&threadAnchor.current&&historyWasClamped(box,threadObserved.current)){
      threadObserved.current=box.scrollTop;
      restoreThreadAnchor(box,threadAnchor.current);
    }else if(rootId!=null&&!(expected!==null&&Math.abs(expected-box.scrollTop)<1)&&
      !(threadObserved.current!==null&&Math.abs(threadObserved.current-box.scrollTop)<0.5)){
      threadObserved.current=box.scrollTop;
      if(hasThreadIntent())noteThreadIntent();
      pinnedToTail.current=nearBottom(box);
      threadAnchor.current=pinnedToTail.current?null:visibleHistoryAnchor(box,THREAD_ROW,'threadMessageId');
    }
    probeEarlier();
    markRead();
  }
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
    if (writeDisabled || sendLock.current || uploadLock.current || busy || uploading || rootId == null || (!content.trim() && !draft.media)) return;
    if ([...content].length > 32768) return toast.error(tr('В сообщении больше 32 768 символов'));
    if(rich&&!richMediaReferencesValid(rich.rich_content,mediaReference(draft.media)))return toast.error(tr("Удалите из текста фотографии, которых больше нет среди вложений"));
    const request = rich?newRichRequest(rich.rich_content,mediaReference(draft.media),null,draft.retry,rootId):newRequest(content, mediaReference(draft.media), null, draft.retry, rootId);
    saveDraft({ retry: request });
    // An unconfirmed send keeps its retry state in memory only. Do not turn
    // an in-flight reply into a duplicate after a browser restart.
    if(rich)draftStorage.writeRich(useAppStore.getState().me?.id,'thread',draftKey,null);
    else draftStorage.write(useAppStore.getState().me?.id,'thread',draftKey,'');
    sendLock.current=true;
    setBusy(true);
    useAppStore.getState().beginComposerOperation(sessionVersion);
    try {
      const msg = rich?await postRichMessage(chatId,request):await postMessage(chatId, content, mediaReference(draft.media), null, request.client_id, rootId);
      const state = useAppStore.getState();
      if (state.sessionVersion !== sessionVersion) return;
      const latest = state.threadDrafts[draftKey] || EMPTY_DRAFT;
      // Preserve text typed while the previous reply is awaiting confirmation.
      // Its successfully sent attachment/retry must not leak into the next reply.
      if(rich){
        const currentRich=state.richThreadDrafts[draftKey];
        if(currentRich?.rich_content&&canonicalStringify(currentRich.rich_content)===canonicalStringify(rich.rich_content)&&samePendingMedia(latest.media,draft.media)){
          state.saveRichThreadDraft(draftKey,blankRich(),sessionVersion,currentRich.active!==false);
        }
        state.saveThreadDraft(draftKey,{retry:null,media:samePendingMedia(latest.media,draft.media)?null:latest.media},sessionVersion);
      }else if ((latest.content || '') === (draft.content || '') && samePendingMedia(latest.media,draft.media)) {
        state.clearThreadDraft(draftKey, sessionVersion);
      } else {
        state.saveThreadDraft(draftKey, {content:latest.content || '', retry:null,
          media:samePendingMedia(latest.media,draft.media) ? null : latest.media}, sessionVersion);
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
    finally { sendLock.current=false; useAppStore.getState().endComposerOperation(sessionVersion); if (mounted.current) setBusy(false); }
  }

  async function attach(file) {
    if (writeDisabled || !file || uploadLock.current || sendLock.current || uploading || busy) return;
    uploadLock.current=true;
    setUploading(true);
    useAppStore.getState().beginComposerOperation(sessionVersion);
    const isCurrent=()=> {
      const live=useAppStore.getState();
      return mounted.current&&live.sessionVersion===sessionVersion&&live.chatVersion===chatVersion;
    };
    try {
      const media=await uploadMediaBatch(file,draft.media,isCurrent);
      if(isCurrent())saveDraft({media,retry:null});
    } catch (e) { if(isCurrent())toast.error(e.message); }
    finally {uploadLock.current=false;useAppStore.getState().endComposerOperation(sessionVersion);if(mounted.current)setUploading(false);}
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
    <div ref={scroll} className={styles.scroll} onScroll={handleThreadScroll}
      onWheel={event=>{if(event.deltaY)noteThreadIntent();}} onTouchMove={noteThreadIntent}
      onPointerDown={event=>{if(event.target===event.currentTarget&&event.button===0){
        if(event.pointerType==='mouse')threadDragging.current=true;
        noteThreadIntent();
      }}}
      onKeyDown={event=>{if(['ArrowUp','ArrowDown','PageUp','PageDown','Home','End',' '].includes(event.key)&&
        !event.target.closest?.('button,a,input,textarea,select,video,[contenteditable]'))noteThreadIntent();}}
      aria-busy={loading}>
      {error && <div role="alert" className={styles.error}>{error}<button onClick={() => load()}>{tr('Повторить')}</button></div>}
      {rootId == null ? <>
        {liveData?.items.map(thread => <button key={thread.root_id} className={styles.threadRow} onClick={() => setRootId(thread.root_id)}>
          <strong>{thread.root ? thread.root.content || thread.root.attachment?.name || tr('Фото') : tr('Исходное сообщение удалено')}</strong>
          <span>{tr('Ответов: {}', thread.reply_count)} · {thread.last_reply.sender_username || ''}{thread.following && ' · ' + tr('Вы подписаны')}</span>
          <small>{thread.last_reply.content || thread.last_reply.attachment?.name || tr('Фото')}</small>
        </button>)}
        {!loading && !error && !liveData?.items.length && <div className={styles.empty}>{tr('Тредов пока нет')}</div>}
        {liveData?.cursor != null && <button className={styles.more} onClick={() => load(true,true)} disabled={loading}>{tr('Ещё треды')}</button>}
      </> : liveData && <>
        <ThreadMessage root compact={compact} message={liveData.root} senderAvatars={senderAvatars} onReact={react} />
        {liveData.cursor != null && <HistoryLoadEdge edgeRef={edgeRef}
          busy={olderPaging?.key===key&&olderPaging.cursor===liveData.cursor&&olderPaging.busy}
          error={olderPaging?.key===key&&olderPaging.cursor===liveData.cursor&&olderPaging.error}
          onRetry={()=>load(true,true)}/>}
        {[...liveData.items].reverse().map((msg,index,rows) => <Fragment key={msg.id}>
          {differentMessageDay(rows[index-1],msg) && <div className={styles.dayDivider}>{fmtDay(msg.created_at)}</div>}
          <ThreadMessage compact={compact} message={msg} showSender={startsSenderGroup(rows[index-1],msg)} senderAvatars={senderAvatars} onEdit={edit} onDelete={remove} onReact={react} />
        </Fragment>)}
      </>}
      {loading && !(rootId!=null&&olderPaging?.key===key&&olderPaging.busy) && <div className={styles.empty}>{tr('Загрузка…')}</div>}
    </div>
    {rootId != null && writeDisabled && <div className={styles.empty}>{tr(peerInactive ? "Аккаунт деактивирован. Отправка недоступна." : "Чат архивирован. Доступно только чтение.")}</div>}
    {!writeDisabled && rootId != null && (!error || liveData) &&
      <ComposerBox key={draftKey} scope="thread" inputRef={composerRef} mention={mention} format={format}
        value={draft.content || ''} placeholder={tr('Ответ в треде')}
        richOptions={{draft:richDraft,enabled:richEnabled,legacyContent:draft.content||'',defer:Boolean(draft.retry&&draft.retry.content_format!==RICH_FORMAT),onChange:saveRich,onSwitch:active=>saveRich(richDraft.rich_content,active),onDiscard:()=>saveRich(null)}}
        sendDisabled={busy || uploading || (activeRich?(!richEnabled||(!richDraft.content?.trim()&&!draft.media)):(!draft.content?.trim() && !draft.media))}
        attachmentDisabled={uploading || busy} uploading={uploading}
        pendingMedia={draft.media}
        onRemoveMedia={id=>saveDraft({media:removeMediaItem(draft.media,id),retry:null})}
        onChange={content=>saveDraft({content})} onSend={send} onFile={attach} onDropFile={attach}>
        {richDraft&&draft.content&&<p role="status">{tr('Форматированный черновик и Markdown-черновик сохранены отдельно.')}</p>}
        {activeRich&&!richEnabled&&<p role="status">{tr('Отправка форматированных сообщений пока недоступна на сервере.')}</p>}
      </ComposerBox>}
  </section>;
}
