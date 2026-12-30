import {mediaReference,pendingMediaItems,packPendingMedia,requestMedia} from '../../../utils/pendingMedia';
import { isFormattedMessage,quoteContent,blankRich,RICH_FORMAT } from '../../../utils/richContent';
import { useMentionComposer } from '../../../hooks/useMentionComposer';
import { useFormattingComposer } from '../../../hooks/useFormattingComposer';
import { tr } from '../../../i18n';
import { isTouchLayout } from '../../../utils/viewport';
import { useRef, useEffect } from 'react';
import useAppStore from '../../../store/useAppStore';
import { ensureContact } from '../../../services/contacts';
import useRichCapability from '../../../hooks/useRichCapability';
import { richMediaReferencesValid,newRichRequest,postRichMessage,postRichDirectMessage,richWriteError } from '../../../services/richMessages';
import { newRequest, postMessage, postDirectMessage } from '../../../services/sendMessage';
import { draftStorage } from '../../../utils/draftStorage';
import ComposerBox from './ComposerBox';
import { growComposer } from '../../../utils/composerGeometry';
import { isComposerFocused,pendingRichDraft } from '../../../utils/composerInput';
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
  const { pendingMedia, isUploading, handleFile, removePending, reorderPending } =
    mediaUpload;
  const chatId = currentChat.id;
  const richDraft=useAppStore(s=>pendingRichDraft(s.richDrafts[chatId]));
  const legacyDraft=useAppStore(s=>s.drafts[chatId]||'');
  const richEnabled=useRichCapability();
  const persistRich=(doc,active=true)=>useAppStore.getState().saveRichDraft(chatId,doc,sessionVersion,active);
  const activeRich=richDraft&&richDraft.active!==false;

  const draft = currentChat.draft === true;
  const starting = useAppStore(s => Boolean(s.directDraftSends[chatId]));
  const mention = useMentionComposer(draft ? null : chatId, chatVersion, inputRef, value => { persist(value); autoGrow(); });
  const format = useFormattingComposer({ inputRef, disabled:starting,
    isCurrent:() => { const live = useAppStore.getState(); return live.sessionVersion === sessionVersion && live.chatVersion === chatVersion && live.currentChat?.id === chatId; },
    onChange:value => { persist(value); autoGrow(); mention.close(); },
    onLimit:error => toast.error(tr(error?.code==='mention_limit'?'В форматированном сообщении не более 256 упоминаний.':'В сообщении больше 32 768 символов')),
  });
  const failed = failedSends[chatId]?.[0];
  function persist(value) {
    edited.current = true;
    saveDraft(chatId,value,sessionVersion);
  }

  function autoGrow() { growComposer(inputRef.current); }

  useEffect(() => {
    const input = inputRef.current;
    edited.current = false;
    if(input&&!input.rich)input.value = useAppStore.getState().drafts[chatId] || '';
    autoGrow();
    setInputRef(inputRef);
    return () => {
      draftStorage.flush();
      setInputRef(null);
    };
  }, [chatId, sessionVersion, setInputRef]);

  useEffect(() => {
    const stored=pendingRichDraft(useAppStore.getState().richDrafts[chatId]);
    if (!me?.id || !inputRef.current || inputRef.current.rich || (stored&&stored.active!==false)) return;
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

  async function sendMessage() {
    if (!currentChat || useAppStore.getState().chatVersion !== chatVersion) return;
    if (useAppStore.getState().isUploading || starting) return;
    const input=inputRef.current;
    if(!input)return;
    const rich=input.rich?input.getSnapshot():null;
    if(rich&&!richEnabled)return toast.error(tr('Отправка форматированных сообщений пока недоступна на сервере.'));
    const raw = rich?.content ?? input.value ?? '';
    const content = rich?raw:raw.trim();
    if ([...content].length > 32768) return toast.error(tr("В сообщении больше 32 768 символов"));
    if (!content.trim() && !pendingMedia) return;
    const state = useAppStore.getState();
    if(rich&&!richMediaReferencesValid(rich.rich_content,mediaReference(pendingMedia)))return toast.error(tr("Удалите из текста фотографии, которых больше нет среди вложений"));
    const request = rich?newRichRequest(rich.rich_content,mediaReference(pendingMedia),replyTo?.id??null,state.retries[chatId]):newRequest(content, mediaReference(pendingMedia), replyTo?.id, state.retries[chatId]);
    if (draft && !state.beginDirectSend(chatId, sessionVersion)) return;
    state.setRetry(chatId, null);

    if (inputRef.current) {
      if(rich){inputRef.current.replaceRich(blankRich());persistRich(blankRich());}
      else { inputRef.current.value = '';persist(''); }
      mention.close();
      autoGrow();
      if (!isTouchLayout() || isComposerFocused(inputRef.current)) inputRef.current.focus({preventScroll:true});
    }

    const sentMedia = packPendingMedia(pendingMediaItems(pendingMedia).map(item=>({...item})));
    const primaryMedia=pendingMediaItems(sentMedia)[0];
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
      const result = rich
        ? (draft?await postRichDirectMessage(currentChat.other_user_id,request):await postRichMessage(chatId,request))
        : (draft?await postDirectMessage(currentChat.other_user_id, request.content, requestMedia(request), request.client_id)
          : await postMessage(chatId, request.content, requestMedia(request), request.reply_to_id, request.client_id));
      if (draft) {
        useAppStore.getState().completeDirectDraft(currentChat, result, chatVersion, sessionVersion, primaryMedia?.id ?? null);
        return;
      }

      if (result && useAppStore.getState().sessionVersion === sessionVersion) {
        if (useAppStore.getState().chatVersion === chatVersion) {
          addMessage({
            ...result,
            content: result.content ?? content,
            sender_id: result.sender_id ?? me?.id,
            created_at: result.created_at || new Date().toISOString(),
            media_url: result.media_url || primaryMedia?.url || null,
            reply_to: result.reply_to || null,
            reactions: result.reactions || [],
          });
        }
        updateChatLastMessage(
          currentChat.id,
          sentMedia && !content ? (primaryMedia.url?.endsWith(".bin") ? "📎 " + primaryMedia.original_name : tr("🖼 Фотография")) : content,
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
        content: raw, ...(rich?{rich_content:rich.rich_content,content_format:RICH_FORMAT}:{}), media: sentMedia, replyId: request.reply_to_id, request,
      }, sessionVersion);
      toast.error(rich&&richWriteError(e)?tr(richWriteError(e)):e.status?e.message:tr("Нет подтверждения отправки. Проверьте историю чата."));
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
    if(failed.content_format===RICH_FORMAT&&!input.rich&&state.richDrafts[chatId]?.content){toast.error(tr('Сначала освободите поле сообщения'));return;}
    if(failed.content_format!==RICH_FORMAT&&input.rich){toast.error(tr('Откройте Markdown, чтобы вернуть этот черновик.'));return;}
    state.setRetry(chatId, failed.request);
    if(failed.content_format===RICH_FORMAT){
      if(input.rich)input.replaceRich(failed.rich_content);else persistRich(failed.rich_content);
    }else{
      input.value = failed.content;persist(input.value);
    }
    autoGrow();
    if (failed.media) state.setPendingMedia(failed.media);
    if (failed.replyId) {
      const original = state.messages.find(m => m.id === failed.replyId);
      if (original) {
        state.setReplyTo({
          id: original.id, ...(isFormattedMessage(original)?quoteContent(original):{content:original.content}), mediaUrl: original.media_url, attachment: original.attachment,
          senderName: original.sender_id === me?.id ? tr("Вы") : original.sender_username || currentChat.name,
        });
      } else {
        toast(tr("Исходное сообщение недоступно. Цитата не добавлена."));
      }
    }
    dismissFailed(chatId);
    input.focus();
  }

  return (
    <ComposerBox key={`${sessionVersion}:${chatId}`} scope="timeline" inputRef={inputRef} mention={mention} format={format}
      placeholder={tr("Сообщение…")} disabled={starting} sendDisabled={isUploading || starting || Boolean(activeRich&&!richEnabled)}
      richOptions={{draft:richDraft,enabled:richEnabled,legacyContent:legacyDraft,defer:starting||Boolean(failed&&failed.content_format!==RICH_FORMAT),onChange:persistRich,onSwitch:active=>persistRich(richDraft.rich_content,active),onDiscard:()=>persistRich(null)}}
      pendingMedia={pendingMedia} uploading={isUploading} onRemoveMedia={removePending} onMoveMedia={reorderPending}
      onChange={persist} onSend={sendMessage} onFile={handleFile}>
      {richDraft&&legacyDraft&&<p role="status">{tr('Форматированный черновик и Markdown-черновик сохранены отдельно.')}</p>}
      {activeRich&&!richEnabled&&<p role="status">{tr('Отправка форматированных сообщений пока недоступна на сервере.')}</p>}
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
              ? (isFormattedMessage(replyTo)?replyTo.content:formatSnippet(replyTo.content))
              : replyTo.attachment?.name || (replyTo.mediaUrl
                ? tr("📷 Фото")
                : '—')}
          </span>
          <button type="button" className={styles.replyClose} aria-label={tr("Отменить ответ")} onClick={clearReplyTo}>
            ✕
          </button>
        </div>
      )}

    </ComposerBox>
  );
}
