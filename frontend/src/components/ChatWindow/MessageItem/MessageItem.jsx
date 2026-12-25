import FileAttachment from '../../FileAttachment';
import { tr, useLanguage } from '../../../i18n';
import { useState, useRef, memo } from 'react';
import useAppStore from '../../../store/useAppStore';
import { useInterfaceStyle } from '../../../store/interfaceStyle';
import MessageSenderAvatar from '../MessageSenderAvatar';
import { senderDisplayName } from '../../../utils/chatPresentation';
import { deleteMessage, promptEditMessage } from '../../../services/messages';
import { groupReactions, reactionPickerPosition, toggleReaction } from '../../../services/reactions';
import { fmtTime, fmtWorkspaceTime } from '../../../utils/format';
import { usePrivateImage } from '../../../hooks/usePrivateImage';
import { formatMessageContent, splitCodeBlocks } from '../../../utils/messageContent';
import ReactionPicker from './ReactionPicker/ReactionPicker';
import MessageContextMenu from './MessageContextMenu/MessageContextMenu';
import CodeBlock from './CodeBlock/CodeBlock';
import toast from 'react-hot-toast';
import styles from './MessageItem.module.css';

const CONTEXT_MENU_WIDTH = 190;
const CONTEXT_MENU_ITEM_HEIGHT = 40;
const CONTEXT_MENU_PADDING = 8;
const CONTEXT_MENU_MARGIN = 8;

function MessageItem({ message, onJump, highlighted, query, selected, onOpenThread, senderAvatars, showSender = true }) {
  useLanguage();
  const me = useAppStore(s => s.me);
  const workspace = useInterfaceStyle(s => s.mode === "workspace");
  const currentChat = useAppStore(s => s.currentChat);
  const archived = Boolean(currentChat?.archived);
  const canEdit = !archived && message.sender_id === me?.id;
  const customEmojis = useAppStore(s => s.customEmojis);
  const { setReplyTo, removeMessage } = useAppStore.getState();
  const [pickerState, setPickerState] = useState({ open: false, top: 0, left: 0 });
  const [ctxMenuState, setCtxMenuState] = useState({ open: false, top: 0, left: 0 });
  const [lightboxUrl, setLightboxUrl] = useState(null);
  const rowRef = useRef(null);

  const isMe = message.sender_id === me?.id;
  const peerRead = useAppStore(s => s.chats.find(c => c.id === currentChat?.id)?.peer_read_through);
  const read = isMe && currentChat?.type === 'direct' && message.id <= (peerRead || 0);

  const formatContent = (text) => formatMessageContent(text, customEmojis, {
    emoji: styles.inlineEmoji,
    link: styles.link, query, selected, mention: styles.mention, mentions: message.mentions,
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
      content: message.content || '',
      mediaUrl: message.media_url || null,
      attachment: message.attachment,
    });
    const { inputRef } = useAppStore.getState();
    if (inputRef?.current) {
      inputRef.current.focus();
    }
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

  async function handleEdit() {
    setCtxMenuState(prev => ({...prev,open:false}));
    try {
      const content = await promptEditMessage(currentChat.id,message);
      const state=useAppStore.getState();
      if (content == null || state.currentChat?.id !== currentChat.id) return;
      const latest=state.messages.find(item=>item.id===message.id);
      if (latest?.change_version === message.change_version && latest?.content === message.content) {
        state.editMessage(message.id,content);
      }
    } catch (error) { toast.error(error.message); }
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
    setPickerState({ open: true, ...reactionPickerPosition(e.currentTarget.getBoundingClientRect(), window.innerWidth, window.innerHeight) });
  };

  function openContextMenu(x,y) {
    const itemCount = Number(Boolean(message.content)) + (canEdit ? 2 : 0);
    const menuHeight = itemCount * CONTEXT_MENU_ITEM_HEIGHT + CONTEXT_MENU_PADDING;

    let top = y;
    let left = x;
    if (left + CONTEXT_MENU_WIDTH > window.innerWidth - CONTEXT_MENU_MARGIN) {
      left = window.innerWidth - CONTEXT_MENU_WIDTH - CONTEXT_MENU_MARGIN;
    }
    if (top + menuHeight > window.innerHeight - CONTEXT_MENU_MARGIN) {
      top = window.innerHeight - menuHeight - CONTEXT_MENU_MARGIN;
    }
    if (left < CONTEXT_MENU_MARGIN) left = CONTEXT_MENU_MARGIN;
    if (top < CONTEXT_MENU_MARGIN) top = CONTEXT_MENU_MARGIN;

    if (itemCount) setCtxMenuState({ open: true, top, left });
  }

  function handleContextMenu(event) {
    if (!canEdit && !message.content) return;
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

  return (
    <>
      <div
        ref={rowRef}
        className={`${styles.row} ${isMe ? styles.me : styles.other} ${highlighted ? styles.highlight : ''}`}
        data-msg-id={message.id}
        data-sender-group-start={workspace ? String(showSender) : undefined}
        onContextMenu={handleContextMenu}
      >
        {workspace && <span className={styles.workspaceGutter}>
          {showSender
            ? <MessageSenderAvatar message={message} avatars={senderAvatars} className={styles.workspaceAvatar} />
            : <time className={styles.continuationTime} title={fmtTime(message.created_at)}>{fmtWorkspaceTime(message.created_at)}</time>}
        </span>}
        <div className={styles.bubbleWrap}>
          {workspace && showSender && <div className={styles.workspaceSender}>
            <strong>{senderDisplayName(message, me, currentChat)}</strong>
            <time>{fmtWorkspaceTime(message.created_at)}</time>
          </div>}
          <div className={styles.bubbleRow}>
            {message.id && !archived && (
              <button className={styles.replyBtn} title={tr("Ответить")} onClick={handleReply}>↩</button>
            )}

            <div className={`${styles.bubble} ${isSingleEmoji ? styles.singleEmoji : ''} ${mediaOnly ? styles.mediaBubble : ''}`}>
              {!workspace && !isMe && currentChat?.type === 'group' && (
                <div className={styles.senderName}>{message.sender_username || '?'}</div>
              )}

              {replyTo && (
                <div className={styles.replyQuote} onClick={handleScrollToReply}>
                  <div className={styles.replyInner}>
                    <span className={styles.replyAuthor}>{replyAuthor}</span>
                    <span className={styles.replyContent}>
                      {replyTo.content
                        ? formatContent(replyTo.content)
                        : replyTo.attachment?.name || (replyTo.media_url ? tr("📷 Фото") : '—')}
                    </span>
                  </div>
                  {replyThumb && <img className={styles.replyThumb} src={replyThumb} alt={tr("фото")} />}
                </div>
              )}

              {message.attachment ? <FileAttachment attachment={message.attachment} /> : message.media_url && (
                <div className={`${styles.media} ${mediaOnly ? styles.mediaOnly : ''}`}>
                  {mediaUrl ? <>
                    <div className={styles.mediaBlur} style={{ backgroundImage: `url(${mediaUrl})` }} />
                    <img src={mediaUrl} alt="photo" loading="lazy" onClick={() => setLightboxUrl(mediaUrl)} />
                  </> : <div className={styles.mediaPlaceholder} role="img" aria-label={tr("Фото")}>📷</div>}
                </div>
              )}

              {message.content && (
                <div className={styles.text}>
                  {splitCodeBlocks(message.content).map((seg, i) =>
                    seg.type === 'code' ? (
                      <CodeBlock key={i} lang={seg.lang} code={seg.content} query={query} selected={selected} />
                    ) : (
                      <span key={i}>{formatContent(seg.content)}</span>
                    ),
                  )}
                </div>
              )}

              <div className={`${styles.meta} ${mediaOnly && !workspace ? styles.metaOverlay : ''}`}>
                {!workspace && <span className={styles.time}>{fmtTime(message.created_at)}</span>}
                {(canEdit || message.content) && <button type="button" className={styles.moreActions} aria-label={tr("Действия с сообщением")}
                  onClick={event => {event.stopPropagation();const rect=event.currentTarget.getBoundingClientRect();openContextMenu(rect.left,rect.bottom);}}>⋯</button>}
                {isMe && currentChat?.type === 'direct' && (
                  <span data-read={read} title={read ? tr("Прочитано") : tr("Отправлено")} className={`${styles.status} ${read ? styles.read : ''}`}>
                    {read ? '✓✓' : '✓'}
                  </span>
                )}
              </div>
            </div>

            {message.id && !archived && (
              <button type="button" className={styles.reactBtn} title={tr("Добавить реакцию")} onClick={handleOpenPicker}>+</button>
            )}
          </div>

          {onOpenThread && message.id && message.thread_root_id == null && (!archived || message.thread_reply_count > 0) && (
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
      </div>

      {pickerState.open && !archived && (
        <ReactionPicker
          position={{ top: pickerState.top, left: pickerState.left }}
          onReact={handleReact}
          onClose={() => setPickerState((prev) => ({ ...prev, open: false }))}
        />
      )}

      {ctxMenuState.open && (canEdit || message.content) && (
        <MessageContextMenu
          position={{ top: ctxMenuState.top, left: ctxMenuState.left }}
          canCopy={!!message.content}
          onCopy={handleCopy}
          onEdit={canEdit ? handleEdit : null}
          onDelete={canEdit ? handleDelete : null}
          onClose={() => setCtxMenuState((prev) => ({ ...prev, open: false }))}
        />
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
