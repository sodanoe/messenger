import { tr, useLanguage } from '../../../i18n';
import { useState, useRef, memo } from 'react';
import useAppStore from '../../../store/useAppStore';
import { deleteDM } from '../../../services/contacts';
import { deleteGroupMessage } from '../../../services/groups';
import { api } from '../../../services/api';
import { fmtTime } from '../../../utils/format';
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

function MessageItem({ message, onJump, highlighted, query, selected, onOpenThread }) {
  useLanguage();
  const me = useAppStore(s => s.me);
  const currentChat = useAppStore(s => s.currentChat);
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
    link: styles.link, query, selected,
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
      if (currentChat.type === 'direct') {
        await deleteDM(currentChat.id, message.id);
      } else {
        await deleteGroupMessage(currentChat.id, message.id);
      }
      if (currentChat.id === useAppStore.getState().currentChat?.id) removeMessage(message.id);
    } catch (e) {
      toast.error(e.message);
    }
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
    const isAlreadySet = (message.reactions || []).some(
      (r) => r.emoji === emoji && r.user_id === me?.id,
    );
    try {
      const baseUrl = `/chats/${currentChat.id}/messages/${message.id}/reactions`;
      if (isAlreadySet) {
        await api(`${baseUrl}/${encodeURIComponent(emoji)}`, 'DELETE');
      } else {
        await api(baseUrl, 'POST', { emoji });
      }
    } catch (e) {
      toast.error(e.message);
    }
  }

  const handleOpenPicker = (e) => {
    const pickerHeight = 60;
    const pickerWidth = Math.min(320, window.innerWidth - 32);
    const margin = 12;
    const rect = e.currentTarget.getBoundingClientRect();
    let top = rect.top - pickerHeight - margin;
    if (top < margin) top = rect.bottom + margin;
    let left = rect.left + rect.width / 2 - pickerWidth / 2;
    if (left + pickerWidth > window.innerWidth - margin) left = window.innerWidth - pickerWidth - margin;
    if (left < margin) left = margin;
    setPickerState({ open: true, top, left });
  };

  function handleContextMenu(e) {
    e.preventDefault();
    e.stopPropagation();
    const itemCount = message.content ? 2 : 1;
    const menuHeight = itemCount * CONTEXT_MENU_ITEM_HEIGHT + CONTEXT_MENU_PADDING;

    let top = e.clientY;
    let left = e.clientX;
    if (left + CONTEXT_MENU_WIDTH > window.innerWidth - CONTEXT_MENU_MARGIN) {
      left = window.innerWidth - CONTEXT_MENU_WIDTH - CONTEXT_MENU_MARGIN;
    }
    if (top + menuHeight > window.innerHeight - CONTEXT_MENU_MARGIN) {
      top = window.innerHeight - menuHeight - CONTEXT_MENU_MARGIN;
    }
    if (left < CONTEXT_MENU_MARGIN) left = CONTEXT_MENU_MARGIN;
    if (top < CONTEXT_MENU_MARGIN) top = CONTEXT_MENU_MARGIN;

    if (isMe || message.content) setCtxMenuState({ open: true, top, left });
  }

  const mediaUrl = usePrivateImage(message.media_url);
  const replyTo = message.reply_to;
  const replyAuthor = replyTo
    ? replyTo.sender_id === me?.id ? tr("Вы") : replyTo.sender_username ||
      (currentChat?.type === 'direct' ? currentChat.name : '#' + replyTo.sender_id)
    : null;
  const replyThumb = usePrivateImage(replyTo?.media_url);

  const reactions = message.reactions || [];
  const grouped = Object.create(null);
  reactions.forEach((r) => {
    if (!grouped[r.emoji]) grouped[r.emoji] = { count: 0, mine: false };
    grouped[r.emoji].count++;
    if (r.user_id === me?.id) grouped[r.emoji].mine = true;
  });

  const mediaOnly = Boolean(message.media_url) && !message.content && !replyTo;

  return (
    <>
      <div
        ref={rowRef}
        className={`${styles.row} ${isMe ? styles.me : styles.other} ${highlighted ? styles.highlight : ''}`}
        data-msg-id={message.id}
        onContextMenu={handleContextMenu}
      >
        <div className={styles.bubbleWrap}>
          <div className={styles.bubbleRow}>
            {message.id && (
              <button className={styles.replyBtn} title={tr("Ответить")} onClick={handleReply}>↩</button>
            )}

            <div className={`${styles.bubble} ${isSingleEmoji ? styles.singleEmoji : ''} ${mediaOnly ? styles.mediaBubble : ''}`}>
              {!isMe && currentChat?.type === 'group' && (
                <div className={styles.senderName}>{message.sender_username || '?'}</div>
              )}

              {replyTo && (
                <div className={styles.replyQuote} onClick={handleScrollToReply}>
                  <div className={styles.replyInner}>
                    <span className={styles.replyAuthor}>{replyAuthor}</span>
                    <span className={styles.replyContent}>
                      {replyTo.content
                        ? formatContent(replyTo.content)
                        : replyTo.media_url ? tr("📷 Фото") : '—'}
                    </span>
                  </div>
                  {replyThumb && <img className={styles.replyThumb} src={replyThumb} alt={tr("фото")} />}
                </div>
              )}

              {message.media_url && (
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

              <div className={`${styles.meta} ${mediaOnly ? styles.metaOverlay : ''}`}>
                <span className={styles.time}>{fmtTime(message.created_at)}</span>
                {isMe && currentChat?.type === 'direct' && (
                  <span data-read={read} title={read ? tr("Прочитано") : tr("Отправлено")} className={`${styles.status} ${read ? styles.read : ''}`}>
                    {read ? '✓✓' : '✓'}
                  </span>
                )}
              </div>
            </div>

            {message.id && (
              <button className={styles.reactBtn} onClick={handleOpenPicker}>+</button>
            )}
          </div>

          {onOpenThread && message.id && message.thread_root_id == null && (
            <button type="button" className={styles.threadBtn} title={tr("Ответить в треде")}
              onClick={() => onOpenThread(message.id)}>{message.thread_reply_count ? tr("Ответов: {}", message.thread_reply_count) : tr("Тред")}</button>
          )}
          {Object.keys(grouped).length > 0 && (
            <div className={styles.reactions}>
              {Object.entries(grouped).map(([emoji, { count, mine }]) => {
                const found = customEmojis.find((e) => `:${e.shortcode}:` === emoji);
                return (
                  <span
                    key={emoji}
                    className={`${styles.pill} ${mine ? styles.mine : ''}`}
                    onClick={() => handleReact(emoji)}
                  >
                    {found ? <img src={found.url} className={styles.pillImg} alt={emoji} /> : emoji}
                    {count > 1 && <span className={styles.count}>{count}</span>}
                  </span>
                );
              })}
            </div>
          )}
        </div>
      </div>

      {pickerState.open && (
        <ReactionPicker
          position={{ top: pickerState.top, left: pickerState.left }}
          onReact={handleReact}
          onClose={() => setPickerState((prev) => ({ ...prev, open: false }))}
        />
      )}

      {ctxMenuState.open && (
        <MessageContextMenu
          position={{ top: ctxMenuState.top, left: ctxMenuState.left }}
          canCopy={!!message.content}
          onCopy={handleCopy}
          onDelete={isMe ? handleDelete : null}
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
