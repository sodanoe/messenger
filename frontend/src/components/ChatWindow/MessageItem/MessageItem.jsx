import { editRichMessage } from '../../../services/richMessages';
import { isFormattedMessage,quoteContent,RICH_FORMAT,richRenderable } from '../../../utils/richContent';
import RichMessageContent from './RichMessageContent';
import { displayMentions } from '../../../services/mentions';
import FileAttachment from '../../FileAttachment';
import { tr, useLanguage } from '../../../i18n';
import { isTouchLayout, visibleViewport } from '../../../utils/viewport';
import { Fragment, useState, useRef, memo } from 'react';
import useAppStore from '../../../store/useAppStore';
import MessageSenderAvatar from '../MessageSenderAvatar';
import { messageMentionsViewer, senderDisplayName } from '../../../utils/chatPresentation';
import { deleteMessage, editMessageContent, copyMessageLink, focusReplyComposer } from '../../../services/messages';
import { groupReactions, reactionPickerPosition, toggleReaction } from '../../../services/reactions';
import { fmtDateTime, fmtWorkspaceTime } from '../../../utils/format';
import { usePrivateImage } from '../../../hooks/usePrivateImage';
import { useMessageSaved } from '../../../hooks/useMessageSaved';
import { useMessagePinned } from '../../../hooks/useMessagePinned';
import { formatMessageContent, splitCodeBlocks } from '../../../utils/messageContent';
import ReactionPicker from './ReactionPicker/ReactionPicker';
import ActionMenu from '../../ActionMenu/ActionMenu';
import CodeBlock from './CodeBlock/CodeBlock';
import InlineMessageEditor from '../MessageInput/InlineMessageEditor';
import toast from 'react-hot-toast';
import styles from './MessageItem.module.css';

const CONTEXT_MENU_WIDTH = 190;
const CONTEXT_MENU_ITEM_HEIGHT = 40;
const CONTEXT_MENU_PADDING = 8;
const CONTEXT_MENU_MARGIN = 8;

function MessageItem({ message, onJump, highlighted, query, selected, onOpenThread, senderAvatars, showSender = true, compact = false }) {
  useLanguage();
  const me = useAppStore(s => s.me);
  const currentChat = useAppStore(s => s.currentChat);
  const archived = Boolean(currentChat?.archived);
  const canEdit = !archived && message.sender_id === me?.id;
  const canEditContent=canEdit&&(!isFormattedMessage(message)||(message.content_format===RICH_FORMAT&&message.rich_content&&message.content_revision));
  const canThread = Boolean(onOpenThread && message.id && message.thread_root_id == null && (!archived || message.thread_reply_count > 0));
  const canReply = Boolean(message.id && !archived);
  const customEmojis = useAppStore(s => s.customEmojis);
  const { setReplyTo, removeMessage } = useAppStore.getState();
  const [pickerState, setPickerState] = useState({ open: false, top: 0, left: 0 });
  const [ctxMenuState, setCtxMenuState] = useState({ open: false, top: 0, left: 0 });
  const [lightboxUrl, setLightboxUrl] = useState(null);
  const [editing,setEditing] = useState(false);
  const [timeVisible,setTimeVisible] = useState(false);
  const saveAction = useMessageSaved(currentChat?.id, message.id, ctxMenuState.open ? ctxMenuState.nonce : null);
  const pinAction = useMessagePinned(currentChat?.id, message.id, ctxMenuState.open && !archived ? ctxMenuState.nonce : null);
  const rowRef = useRef(null);

  const isMe = message.sender_id === me?.id;
  const peerRead = useAppStore(s => s.chats.find(c => c.id === currentChat?.id)?.peer_read_through);
  const read = isMe && currentChat?.type === 'direct' && message.id <= (peerRead || 0);

  const formatContent = (text, preview = false) => formatMessageContent(text, customEmojis, {
    preview, query, selected, emoji: styles.inlineEmoji, mention: styles.mention,
    mentions: displayMentions(preview ? (message.reply_to || {}) : message),
  });

  const trimmed = message.content?.trim() || '';
  const isSingleCustomEmoji = /^:[a-zA-Z0-9_]+:$/.test(trimmed);
  const isSingleUnicodeEmoji = trimmed.length > 0 && /^\p{Emoji}$/u.test(trimmed);
  const isSingleEmoji = (isSingleCustomEmoji || isSingleUnicodeEmoji) && !message.media_url;

  function handleReply() {
    setReplyTo({
      id: message.id,
      senderId: message.sender_id,
      senderName: isMe ? tr("Вы") : message.sender_username || currentChat?.name,
      ...(isFormattedMessage(message)?quoteContent(message):{content:message.content||''}),
      mediaUrl: message.media_url || null,
      attachment: message.attachment,
    });
    focusReplyComposer();
  }

  function handleScrollToReply() {
    if (!replyTo?.id) return;
    if (!onJump(replyTo.id)) toast(tr("Сначала загрузите более ранние сообщения"));
  }

  async function handleDelete() {
    setCtxMenuState((prev) => ({ ...prev, open: false }));
    if (!confirm(tr("Удалить сообщение?"))) return;
    try {
      await deleteMessage(currentChat.id, message.id);
      if (currentChat.id === useAppStore.getState().currentChat?.id) removeMessage(message.id);
    } catch (e) {
      toast.error(e.message);
    }
  }

  function handleEdit() {
    setCtxMenuState(prev => ({...prev,open:false}));
    setEditing(true);
  }

  async function saveEdit(content, original) {
    const before=useAppStore.getState();
    if(before.currentChat?.id!==currentChat.id) return;
    const latest=before.messages.find(item=>item.id===message.id);
    if(!latest || (original?.content_revision?latest.content_revision!==original.content_revision:(latest.content || '')!==original)) throw new Error(tr('Сообщение уже изменилось. Отмените и откройте его заново.'));
    const response=original?.content_revision?await editRichMessage(currentChat.id,message.id,content.rich_content,original.content_revision):await editMessageContent(currentChat.id,message.id,content,original);
    const state=useAppStore.getState();
    if(state.sessionVersion!==before.sessionVersion || state.chatVersion!==before.chatVersion || state.currentChat?.id!==currentChat.id) return;
    const live=state.messages.find(item=>item.id===message.id);
    if(original?.content_revision){
      if(richRenderable(response)&&typeof response.content_revision==='string'&&Number.isInteger(response.change_version))
        state.editMessage(message.id,response.content,response.change_version,response.mentions,response.group_mention,response);
    }else if(live?.change_version===latest.change_version && live?.content===latest.content) state.editMessage(message.id,content);
  }

  async function handleCopy() {
    setCtxMenuState((prev) => ({ ...prev, open: false }));
    try {
      await navigator.clipboard.writeText(message.content || '');
      toast.success(tr("Скопировано"));
    } catch {
      toast.error(tr("Не удалось скопировать"));
    }
  }

  async function handleReact(emoji) {
    setPickerState((prev) => ({ ...prev, open: false }));
    try {
      await toggleReaction(currentChat.id, message.id, emoji, message.reactions || [], me?.id);
    } catch (e) {
      toast.error(e.message);
    }
  }

  const handleOpenPicker = (e) => {
    const viewport = visibleViewport();
    setPickerState({ open: true, ...reactionPickerPosition(e.currentTarget.getBoundingClientRect(), viewport.width, viewport.height, viewport.top) });
  };

  const actionItems = [
    ...(compact && canReply ? [{key:'reply', label:tr("Ответить"), icon:'↩', run:handleReply}] : []),
    ...(compact && canThread ? [{key:'thread', label:tr(archived ? "Открыть тред" : "Ответить в треде"), icon:'☰', run:() => onOpenThread(message.id)}] : []),
    ...(compact && canReply ? [{key:'react', label:tr("Добавить реакцию"), icon:'☺', run:() => {
      const viewport = visibleViewport();
      const rect = ctxMenuState.anchor;
      if (rect) setPickerState({open:true, ...reactionPickerPosition(rect, viewport.width, viewport.height, viewport.top)});
    }}] : []),
    ...(message.content ? [{key:'copy', label:tr("Скопировать"), icon:'▢', run:handleCopy}] : []),
    ...(message.id && currentChat?.id ? [{key:'link', label:tr("Скопировать ссылку"), icon:'↗', run:() => copyMessageLink(currentChat.id, message.id)}, saveAction] : []),
    ...(!archived && message.id ? [pinAction] : []),
    ...(canEdit ? [
      ...(canEditContent?[{key:'edit', label:tr("Редактировать"), icon:'✎', run:handleEdit}]:[]),
      {key:'delete', label:tr("Удалить"), icon:'⌫', danger:true, run:handleDelete},
    ] : []),
  ];

  function openContextMenu(x,y) {
    const itemCount = actionItems.length;
    const menuHeight = itemCount * CONTEXT_MENU_ITEM_HEIGHT + CONTEXT_MENU_PADDING;

    const viewport = visibleViewport();
    let top = y;
    let left = x;
    if (left + CONTEXT_MENU_WIDTH > viewport.width - CONTEXT_MENU_MARGIN) {
      left = viewport.width - CONTEXT_MENU_WIDTH - CONTEXT_MENU_MARGIN;
    }
    if (top + menuHeight > viewport.top + viewport.height - CONTEXT_MENU_MARGIN) {
      top = viewport.top + viewport.height - menuHeight - CONTEXT_MENU_MARGIN;
    }
    if (left < CONTEXT_MENU_MARGIN) left = CONTEXT_MENU_MARGIN;
    if (top < viewport.top + CONTEXT_MENU_MARGIN) top = viewport.top + CONTEXT_MENU_MARGIN;

    const anchor = rowRef.current?.getBoundingClientRect();
    if (itemCount) setCtxMenuState(previous => ({open:true, top, left, anchor, nonce:(previous.nonce || 0) + 1}));
  }

  function handleContextMenu(event) {
    if(editing) return;
    if (!actionItems.length) return;
    event.preventDefault();
    event.stopPropagation();
    openContextMenu(event.clientX,event.clientY);
  }

  const mediaUrl = usePrivateImage(message.attachment ? null : message.media_url);
  const replyTo = message.reply_to;
  const replyAuthor = replyTo
    ? replyTo.sender_id === me?.id ? tr("Вы") : replyTo.sender_username ||
      (currentChat?.type === 'direct' ? currentChat.name : '#' + replyTo.sender_id)
    : null;
  const replyThumb = usePrivateImage(replyTo?.attachment ? null : replyTo?.media_url);

  const grouped = groupReactions(message.reactions || [], me?.id);

  const mediaOnly = Boolean(message.media_url) && !message.attachment && !message.content && !replyTo;

  const deliveryStatus=isMe&&currentChat?.type==='direct'?<span data-read={read} role="img"
    aria-label={tr(read?"Прочитано":"Отправлено")} title={tr(read?"Прочитано":"Отправлено")} className={`${styles.status} ${read?styles.read:''}`}>
    {read?'✓✓':'✓'}
  </span>:null;
  const textContent=!(editing&&canEditContent)&&message.content&&<div className={styles.text}>
    {isFormattedMessage(message)?<RichMessageContent {...{message,query,selected,customEmojis}} emojiClass={styles.inlineEmoji} mentionClass={styles.mention}/>:splitCodeBlocks(message.content).map((seg,i)=>
      seg.type==='code'?<CodeBlock key={i} lang={seg.lang} code={seg.content} query={query} selected={selected}/>:
        <Fragment key={i}>{formatContent(seg.content)}</Fragment>,
    )}
  </div>;

  return (
    <>
      <div
        ref={rowRef}
        className={`${styles.row} ${highlighted ? styles.highlight : ''}`}
        data-msg-id={message.id}
        data-sender-group-start={String(showSender)}
        data-editing={String(editing && canEdit)}
        data-own={String(isMe)}
        data-mentioned={String(messageMentionsViewer(message,me?.id))}
        data-time-visible={String(timeVisible)}
        data-actions-open={String(ctxMenuState.open || pickerState.open)}
        tabIndex={0}
        onClick={event=>{
          if(isTouchLayout() && !showSender && !event.target.closest?.('button,a,input,textarea,select,video,[contenteditable],[data-inline-editor]') && !window.getSelection()?.toString()) setTimeVisible(value=>!value);
        }}
        onContextMenu={handleContextMenu}
      >
        <span className={styles.workspaceGutter}>
          {showSender
            ? <MessageSenderAvatar message={message} avatars={senderAvatars} className={styles.workspaceAvatar} />
            : <time className={styles.continuationTime} title={fmtDateTime(message.created_at)}>{fmtWorkspaceTime(message.created_at)}</time>}
        </span>
        <div className={styles.bubbleWrap}>
          {showSender && <div className={styles.workspaceSender}>
            <strong>{senderDisplayName(message, me, currentChat)}</strong>
            {message.sender_is_bot && <span className={styles.botBadge}>{tr('Бот')}</span>}
            <time title={fmtDateTime(message.created_at)}>{fmtWorkspaceTime(message.created_at)}</time>
          </div>}
          <div className={styles.bubbleRow}>

            <div className={`${styles.bubble} ${isSingleEmoji ? styles.singleEmoji : ''} ${mediaOnly ? styles.mediaBubble : ''}`}>
              {replyTo && (
                <div className={styles.replyQuote} onClick={handleScrollToReply}>
                  <div className={styles.replyInner}>
                    <span className={styles.replyAuthor}>{replyAuthor}</span>
                    <span className={styles.replyContent}>
                      {replyTo.content
                        ? (isFormattedMessage(replyTo)?replyTo.content:formatContent(replyTo.content, true))
                        : replyTo.attachment?.name || (replyTo.media_url ? tr("📷 Фото") : '—')}
                    </span>
                  </div>
                  {replyThumb && <img className={styles.replyThumb} src={replyThumb} alt={tr("фото")} />}
                </div>
              )}

              {message.attachment ? <FileAttachment attachment={message.attachment} inlineVideo posterOwner={isMe} /> : message.media_url && (
                <div className={`${styles.media} ${mediaOnly ? styles.mediaOnly : ''}`}>
                  {mediaUrl ? <>
                    <div className={styles.mediaBlur} style={{ backgroundImage: `url(${mediaUrl})` }} />
                    <img src={mediaUrl} alt="photo" loading="lazy" onClick={() => setLightboxUrl(mediaUrl)} />
                  </> : <div className={styles.mediaPlaceholder} role="img" aria-label={tr("Фото")}>📷</div>}
                </div>
              )}

              {editing && canEditContent ? <>
                <InlineMessageEditor key={message.id} chatId={currentChat.id} message={message} onSave={saveEdit} onCancel={()=>setEditing(false)} />
                {deliveryStatus&&<div className={styles.meta}>{deliveryStatus}</div>}
              </> : textContent ? (
                deliveryStatus?<div className={styles.textWithStatus}>{textContent}{deliveryStatus}</div>:textContent
              ) : deliveryStatus&&<div className={styles.meta}>{deliveryStatus}</div>}
            </div>

          </div>

          {canThread && message.thread_reply_count > 0 && (
            <button type="button" className={styles.threadBtn} data-has-replies={Boolean(message.thread_reply_count)} title={tr(archived ? "Открыть тред" : "Ответить в треде")}
              onClick={() => onOpenThread(message.id)}>{message.thread_reply_count ? tr("Ответов: {}", message.thread_reply_count) : tr("Тред")}</button>
          )}
          {grouped.length > 0 && (
            <div className={styles.reactions}>
              {grouped.map(({ emoji, count, mine, customUrl }) => {
                const found = customEmojis.find((e) => `:${e.shortcode}:` === emoji);
                const url = found?.url || customUrl;
                return (
                  <button type="button" key={emoji}
                    className={`${styles.pill} ${mine ? styles.mine : ''}`}
                    aria-pressed={mine} disabled={archived} title={tr(mine ? 'Снять реакцию {}' : 'Добавить реакцию {}', emoji)}
                    onClick={() => handleReact(emoji)}
                  >
                    {url ? <img src={url} className={styles.pillImg} alt={emoji} /> : emoji}
                    {count > 1 && <span className={styles.count}>{count}</span>}
                  </button>
                );
              })}
            </div>
          )}
        </div>
        {!editing && !compact && actionItems.length > 0 && <div className={styles.actionRail} data-action-rail="" role="group" aria-label={tr('Панель действий')}>
          {canReply && <button type="button" className={styles.reactBtn} title={tr('Добавить реакцию')} aria-label={tr('Добавить реакцию')} onClick={handleOpenPicker}>☺+</button>}
          {canReply && <button type="button" className={styles.replyBtn} title={tr('Ответить')} aria-label={tr('Ответить')} onClick={handleReply}>↩</button>}
          {canThread && !message.thread_reply_count && <button type="button" className={styles.threadBtn} data-has-replies="false"
            title={tr(archived?'Открыть тред':'Ответить в треде')} onClick={()=>onOpenThread(message.id)}>☰ {tr('Тред')}</button>}
          <button type="button" className={styles.moreActions} aria-label={tr('Действия с сообщением')} title={tr('Действия с сообщением')}
            aria-haspopup="dialog" aria-expanded={ctxMenuState.open}
            onClick={event=>{event.stopPropagation();const rect=event.currentTarget.getBoundingClientRect();openContextMenu(rect.left,rect.bottom);}}>⋯</button>
        </div>}
        {!editing && compact && actionItems.length > 0 && <button type="button" className={styles.compactActions} aria-label={tr("Действия с сообщением")}
          aria-haspopup="dialog" aria-expanded={ctxMenuState.open}
          onClick={event => {event.stopPropagation(); const rect = event.currentTarget.getBoundingClientRect(); openContextMenu(rect.left, rect.bottom);}}>⋯</button>}
      </div>

      {pickerState.open && !archived && (
        <ReactionPicker
          position={{ top: pickerState.top, left: pickerState.left }}
          onReact={handleReact}
          onClose={() => setPickerState((prev) => ({ ...prev, open: false }))}
        />
      )}

      {ctxMenuState.open && actionItems.length > 0 && (
        <ActionMenu title={tr("Действия с сообщением")} compact={compact}
          position={{ top: ctxMenuState.top, left: ctxMenuState.left }} actions={actionItems}
          onClose={() => setCtxMenuState((prev) => ({ ...prev, open: false }))} />
      )}

      {lightboxUrl && (
        <div className={styles.lightbox} onClick={() => setLightboxUrl(null)}>
          <button className={styles.lightboxClose} onClick={() => setLightboxUrl(null)}>✕</button>
          <img src={lightboxUrl} alt="" onClick={(e) => e.stopPropagation()} />
        </div>
      )}
    </>
  );
}

export default memo(MessageItem);
