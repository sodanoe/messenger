import { ATTACHMENT_ACCEPT } from '../../../services/api';
import { useMentionComposer } from '../../../hooks/useMentionComposer';
import { useFormattingComposer } from '../../../hooks/useFormattingComposer';
import FormattingToolbar, { FormattingToggle } from '../FormattingToolbar/FormattingToolbar';
import MentionSuggestions from '../MentionSuggestions/MentionSuggestions';
import { tr } from '../../../i18n';
import { isTouchLayout, visibleViewport } from '../../../utils/viewport';
import { useRef, useState, useEffect } from 'react';
import useAppStore from '../../../store/useAppStore';
import { ensureContact } from '../../../services/contacts';
import { newRequest, postMessage, postDirectMessage } from '../../../services/sendMessage';
import { draftStorage } from '../../../utils/draftStorage';
import QuickEmojiBar from './QuickEmojiBar/QuickEmojiBar';
import toast from 'react-hot-toast';
import styles from './MessageInput.module.css';

export default function MessageInput({ mediaUpload, searchOpen }) {
  const inputRef = useRef(null);
  const edited = useRef(false);
  const tailRequest = useAppStore(s => s.tailRequest);
  useEffect(() => {
    if (!searchOpen && !isTouchLayout()) inputRef.current?.focus({ preventScroll: true });
  }, [tailRequest, searchOpen]);
  const currentChat = useAppStore(s => s.currentChat);
  const chatVersion = useAppStore(s => s.chatVersion);
  const sessionVersion = useAppStore(s => s.sessionVersion);
  const failedSends = useAppStore(s => s.failedSends);
  const me = useAppStore(s => s.me);
  const replyTo = useAppStore(s => s.replyTo);
  const customEmojis = useAppStore(s => s.customEmojis);
  const { saveDraft, dismissFailed, clearReplyTo, addMessage, updateChatLastMessage, setInputRef } = useAppStore.getState();
  const { pendingMedia, isUploading, handleFile, removePending } =
    mediaUpload;
  const chatId = currentChat.id;
  const draft = currentChat.draft === true;
  const starting = useAppStore(s => Boolean(s.directDraftSends[chatId]));
  const mention = useMentionComposer(draft ? null : chatId, chatVersion, inputRef, value => { inputRef.current.value = value; persist(value); autoGrow(); });
  const format = useFormattingComposer({ inputRef, disabled:starting,
    isCurrent:() => { const live = useAppStore.getState(); return live.sessionVersion === sessionVersion && live.chatVersion === chatVersion && live.currentChat?.id === chatId; },
    onChange:value => { persist(value); autoGrow(); mention.close(); },
    onLimit:() => toast.error(tr('В сообщении больше 32 768 символов')),
  });
  const failed = failedSends[chatId]?.[0];
  const [emojiBarOpen, setEmojiBarOpen] = useState(false);
  const [emojiBarPos, setEmojiBarPos] = useState({ top: 0, left: 0 });
  const [isDragOver, setIsDragOver] = useState(false); // ← фикс

  function persist(value) {
    edited.current = true;
    saveDraft(chatId,value,sessionVersion);
  }

  function autoGrow() {
    const el = inputRef.current;
    if (!el) return;
    el.style.height = 'auto';
    el.style.height = Math.min(el.scrollHeight, 120) + 'px';
  }

  useEffect(() => {
    const input = inputRef.current;
    edited.current = false;
    input.value = useAppStore.getState().drafts[chatId] || '';
    autoGrow();
    setInputRef(inputRef);
    return () => {
      draftStorage.flush();
      setInputRef(null);
    };
  }, [chatId, sessionVersion, setInputRef]);

  useEffect(() => {
    if (!me?.id || !inputRef.current) return;
    if (edited.current) saveDraft(chatId,inputRef.current.value,sessionVersion);
    else {
      inputRef.current.value = useAppStore.getState().drafts[chatId] || '';
      autoGrow();
    }
  }, [me?.id, chatId, sessionVersion, saveDraft]);

  const formatSnippet = (text) => {
    if (!text) return '';
    const parts = text.split(/(:[a-zA-Z0-9_]+:)/g);
    return parts.map((part, i) => {
      if (part.startsWith(':') && part.endsWith(':')) {
        const code = part.slice(1, -1);
        const found = customEmojis.find((e) => e.shortcode === code);
        if (found) {
          return (
            <img
              key={i}
              src={found.url}
              style={{
                height: 16,
                width: 16,
                verticalAlign: 'middle',
                objectFit: 'contain',
                margin: '0 1px',
              }}
              alt={part}
            />
          );
        }
      }
      return part;
    });
  };

  function handleEmojiBtn(e) {
    const pickerHeight = 450;
    const pickerWidth = 352;
    const margin = 16;
    const viewport = visibleViewport();
    if (isTouchLayout()) {
      inputRef.current?.blur();
      setEmojiBarPos({ top: viewport.top + margin, left: margin });
    } else {
      const rect = e.currentTarget.getBoundingClientRect();
      let top = rect.top - pickerHeight - margin;
      let left = rect.left + rect.width / 2 - pickerWidth / 2;
      if (left + pickerWidth > window.innerWidth - margin)
        left = window.innerWidth - pickerWidth - margin;
      if (left < margin) left = margin;
      setEmojiBarPos({ top, left });
    }
    setEmojiBarOpen(true);
  }

  function handleEmojiSelect(emoji) {
    const el = inputRef.current;
    if (!el) return;
    const start = el.selectionStart;
    const end = el.selectionEnd;
    el.value = el.value.slice(0, start) + emoji + el.value.slice(end);
    el.selectionStart = el.selectionEnd = start + emoji.length;
    persist(el.value);
    if (!isTouchLayout()) el.focus({preventScroll:true});
    autoGrow();
  }

  async function sendMessage() {
    if (!currentChat || useAppStore.getState().chatVersion !== chatVersion) return;
    if (isUploading || starting) return;
    const raw = inputRef.current?.value || '';
    const content = raw.trim();
    if ([...content].length > 32768) return toast.error(tr("В сообщении больше 32 768 символов"));
    if (!content && !pendingMedia) return;
    const state = useAppStore.getState();
    const request = newRequest(content, pendingMedia?.id, replyTo?.id, state.retries[chatId]);
    if (draft && !state.beginDirectSend(chatId, sessionVersion)) return;
    state.setRetry(chatId, null);

    if (inputRef.current) {
      inputRef.current.value = '';
      persist('');
      mention.close();
      autoGrow();
      if (!isTouchLayout() || document.activeElement === inputRef.current) inputRef.current.focus({preventScroll:true});
    }

    const sentMedia = pendingMedia ? { ...pendingMedia } : null;
    clearReplyTo();
    removePending();

    state.beginComposerOperation(sessionVersion);
    try {
      if (!draft && currentChat.type === 'direct' && currentChat.contact_status === null && currentChat.other_user_id) {
        await ensureContact(currentChat.name);
        const live = useAppStore.getState();
        if (live.sessionVersion !== sessionVersion) return;
        live.setChats(live.chats.map(c => c.id === chatId ? { ...c, contact_status: 'accepted' } : c));
      }
      const result = draft
        ? await postDirectMessage(currentChat.other_user_id, request.content, request.media_id, request.client_id)
        : await postMessage(chatId, request.content, request.media_id, request.reply_to_id, request.client_id);
      if (draft) {
        useAppStore.getState().completeDirectDraft(currentChat, result, chatVersion, sessionVersion, sentMedia?.id ?? null);
        return;
      }

      if (result && useAppStore.getState().sessionVersion === sessionVersion) {
        if (useAppStore.getState().chatVersion === chatVersion) {
          addMessage({
            ...result,
            content: result.content ?? content,
            sender_id: result.sender_id ?? me?.id,
            created_at: result.created_at || new Date().toISOString(),
            media_url: result.media_url || sentMedia?.url || null,
            reply_to: result.reply_to || null,
            reactions: result.reactions || [],
          });
        }
        updateChatLastMessage(
          currentChat.id,
          sentMedia && !content ? (sentMedia.url?.endsWith(".bin") ? "📎 " + sentMedia.original_name : tr("🖼 Фотография")) : content,
          result.created_at || new Date().toISOString(),
          result.id,
          result.sender_id ?? me?.id,
        );
      }
    } catch (e) {
      const state = useAppStore.getState();
      if (state.sessionVersion !== sessionVersion) return;
      // Сохраняем исходный ключ, пока пользователь не изменит сообщение.
      state.queueFailed(chatId, {
        content: raw, media: sentMedia, replyId: request.reply_to_id, request,
      }, sessionVersion);
      toast.error(e.status ? e.message : tr("Нет подтверждения отправки. Проверьте историю чата."));
    } finally {
      const live = useAppStore.getState();
      live.endComposerOperation(sessionVersion);
      if (draft) live.finishDirectSend(chatId, sessionVersion);
    }
  }

  function restoreFailed() {
    const input = inputRef.current;
    const state = useAppStore.getState();
    if (!failed || !input || starting || state.chatVersion !== chatVersion) return;
    if (input.value || state.isUploading || state.pendingMedia || state.replyTo) {
      toast.error(tr("Сначала освободите поле сообщения"));
      return;
    }
    state.setRetry(chatId, failed.request);
    input.value = failed.content;
    persist(input.value);
    autoGrow();
    if (failed.media) state.setPendingMedia(failed.media);
    if (failed.replyId) {
      const original = state.messages.find(m => m.id === failed.replyId);
      if (original) {
        state.setReplyTo({
          id: original.id, content: original.content, mediaUrl: original.media_url, attachment: original.attachment,
          senderName: original.sender_id === me?.id ? tr("Вы") : original.sender_username || currentChat.name,
        });
      } else {
        toast(tr("Исходное сообщение недоступно. Цитата не добавлена."));
      }
    }
    dismissFailed(chatId);
    input.focus();
  }

  function handleKey(e) {
    const isMobile = isTouchLayout();
    if (e.nativeEvent.isComposing || format.handleKey(e) || mention.handleKey(e)) return;
    if (e.key === 'Enter') {
      if (!isMobile && !e.shiftKey) {
        e.preventDefault();
        sendMessage();
      }
    }
  }

  function onFileChange(e) {
    const file = e.target.files?.[0];
    if (file && !starting) handleFile(file);
    e.target.value = '';
  }

  // ← фикс: используем стейт вместо classList
  function onDragOver(e) {
    e.preventDefault();
    if ([...(e.dataTransfer?.types || [])].includes('Files'))
      setIsDragOver(true);
  }

  function onDragLeave(e) {
    if (e.currentTarget.contains(e.relatedTarget)) return;
    setIsDragOver(false);
  }

  function onDrop(e) {
    e.preventDefault();
    setIsDragOver(false);
    // Событие всплывает до единственного обработчика файла в ChatWindow.
  }

  return (
    <div
      className={styles.wrap}
      onDragOver={onDragOver}
      onDragLeave={onDragLeave}
      onDrop={onDrop}
    >
      {failed && (
        <div className={styles.replyPreview} role="status">
          <span className={styles.replyText}>
            {tr("Отправка не подтверждена ·")} {failed.content.slice(0, 100) || tr("Фотография")}
          </span>
          <button type="button" className={styles.restore} onClick={restoreFailed}>
            {tr("Вернуть в поле")}
          </button>
          <button type="button" className={styles.replyClose}
            aria-label={tr("Убрать из неотправленных")} onClick={() => dismissFailed(chatId)}>✕</button>
        </div>
      )}
      {replyTo && (
        <div className={styles.replyPreview}>
          <span className={styles.replyIcon}>↩</span>
          <span className={styles.replyText}>
            {replyTo.senderName}:{' '}
            {replyTo.content
              ? formatSnippet(replyTo.content)
              : replyTo.attachment?.name || (replyTo.mediaUrl
                ? tr("📷 Фото")
                : '—')}
          </span>
          <button type="button" className={styles.replyClose} aria-label={tr("Отменить ответ")} onClick={clearReplyTo}>
            ✕
          </button>
        </div>
      )}

      {pendingMedia && (
        <div className={styles.mediaPreview}>
          {pendingMedia.previewUrl ? <img
            src={pendingMedia.previewUrl}
            alt="preview"
            style={{ opacity: isUploading ? 0.5 : 1 }}
          /> : <div className={styles.filePreview}>📎 {pendingMedia.original_name || tr("Файл")}</div>}
          {isUploading ? (
            <div className={styles.uploadingOverlay}>
              <div className={styles.spinner} />
            </div>
          ) : (
            <button className={styles.removeMedia} onClick={removePending}>
              ✕
            </button>
          )}
        </div>
      )}

      <FormattingToolbar format={format} />
      <div className={styles.row}>
        <label className={styles.attachBtn} title={tr("Прикрепить файл")}>
          <svg
            width="22"
            height="22"
            viewBox="0 0 24 24"
            fill="none"
            stroke="currentColor"
            strokeWidth="1.5"
            strokeLinecap="round"
            strokeLinejoin="round"
          >
            <path d="M21.44 11.05l-9.19 9.19a6 6 0 01-8.49-8.49l9.19-9.19a4 4 0 015.66 5.66L9.41 17.41a2 2 0 01-2.83-2.83l8.49-8.48" />
          </svg>
          <input
            type="file"
            accept={ATTACHMENT_ACCEPT}
            style={{ display: 'none' }}
            onChange={onFileChange}
            disabled={starting}
          />
        </label>

        {/* ← фикс: isDragOver вместо styles.dragOver хардкодом */}
        <div
          className={`${styles.inputArea} ${isDragOver ? styles.dragOver : ''}`}
        >
          <MentionSuggestions composer={mention} />
          <textarea
            {...mention.inputProps}
            ref={inputRef}
            className={styles.textarea}
            rows={1}
            disabled={starting}
            placeholder={tr("Сообщение…")}
            onKeyDown={handleKey}
            onInput={e => { persist(e.currentTarget.value); autoGrow(); mention.update(e.currentTarget.value, e.currentTarget.selectionStart); }}
            onClick={e => mention.update(e.currentTarget.value, e.currentTarget.selectionStart)}
            onBlur={mention.close}
          />
          <FormattingToggle format={format} />
          <button
            className={styles.emojiBtn}
            onClick={handleEmojiBtn}
            disabled={starting}
            title={tr("Эмодзи")}
          >
            <svg
              width="20"
              height="20"
              viewBox="0 0 24 24"
              fill="none"
              stroke="currentColor"
              strokeWidth="1.5"
              strokeLinecap="round"
              strokeLinejoin="round"
            >
              <circle cx="12" cy="12" r="10" />
              <path d="M8 14s1.5 2 4 2 4-2 4-2" />
              <line x1="9" y1="9" x2="9.01" y2="9" />
              <line x1="15" y1="9" x2="15.01" y2="9" />
            </svg>
          </button>
        </div>

        <button
          className={styles.sendBtn}
          title={tr("Отправить")}
          aria-label={tr("Отправить")}
          onPointerDown={event => { if (document.activeElement === inputRef.current) event.preventDefault(); }}
          onClick={sendMessage}
          disabled={isUploading || starting}
        >
          <svg
            width="20"
            height="20"
            viewBox="0 0 24 24"
            fill="none"
            stroke="currentColor"
            strokeWidth="2"
            strokeLinecap="round"
            strokeLinejoin="round"
          >
            <path d="M5 12h14M12 5l7 7-7 7" />
          </svg>
        </button>
      </div>

      {emojiBarOpen && (
        <QuickEmojiBar
          position={emojiBarPos}
          onSelect={handleEmojiSelect}
          onClose={() => setEmojiBarOpen(false)}
        />
      )}
    </div>
  );
}
