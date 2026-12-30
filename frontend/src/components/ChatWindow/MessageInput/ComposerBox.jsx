import {pendingMediaItems,isPendingImage} from '../../../utils/pendingMedia';
import {usePrivateImage} from '../../../hooks/usePrivateImage';
import { useLayoutEffect, useMemo, useRef, useState } from 'react';
import { ATTACHMENT_ACCEPT } from '../../../services/api';
import { tr } from '../../../i18n';
import { isTouchLayout, visibleViewport } from '../../../utils/viewport';
import { growComposer } from '../../../utils/composerGeometry';
import { applyComposerEdit, isComposerComposing, isComposerFocused } from '../../../utils/composerInput';
import { parseGiphyPermalink } from '../../../utils/giphyPermalink';
import { useRichComposerMode } from '../../../hooks/useRichComposerMode';
import ComposerInput from './ComposerInput';
import FormattingToolbar, { FormattingToggle } from '../FormattingToolbar/FormattingToolbar';
import MentionSuggestions from '../MentionSuggestions/MentionSuggestions';
import QuickEmojiBar from './QuickEmojiBar/QuickEmojiBar';
import styles from './MessageInput.module.css';

function PendingPreview({item,disabled,rich,onInsert,onRemove,onMove,canMoveLeft,canMoveRight}) {
  const image=usePrivateImage(isPendingImage(item)?item.url:null);
  return <div className={styles.mediaPreview}>
    {image?<img src={image} alt={item.original_name||tr('Фото')}/>:<div className={styles.filePreview}>📎 <span>{item.original_name||tr('Файл')}</span></div>}
    <button type="button" className={styles.removeMedia} onClick={onRemove} disabled={disabled} aria-label={tr('Удалить')}>✕</button>
    {onMove&&<div className={styles.mediaOrder}>
      <button type="button" disabled={disabled||!canMoveLeft} onClick={()=>onMove(-1)} aria-label={tr('Фото раньше')}>←</button>
      <button type="button" disabled={disabled||!canMoveRight} onClick={()=>onMove(1)} aria-label={tr('Фото позже')}>→</button>
    </div>}
    {rich&&isPendingImage(item)&&<button type="button" className={styles.insertMedia} disabled={disabled} onPointerDown={event=>event.preventDefault()} onClick={onInsert}>{tr('В текст')}</button>}
  </div>;
}

// Shared presentation and interaction rules. The two controllers retain their
// own drafts, upload state, retry keys, permissions and transport.
export default function ComposerBox({ inputRef, mention, format, value, scope,
  placeholder, disabled = false, sendDisabled = false, attachmentDisabled = false,
  pendingMedia, uploading, onRemoveMedia, onMoveMedia, onChange, onSend, onFile, onDropFile,
  children, richOptions }) {
  const fileRef = useRef(null);
  const stagedAttachments = useMemo(()=>pendingMediaItems(pendingMedia),[pendingMedia]);
  const [emojiPosition, setEmojiPosition] = useState(null);
  const mode=useRichComposerMode(inputRef,richOptions);
  const [,bumpSelection]=useState(0);
  function richSelection(){bumpSelection(v=>v+1);mention.updateRich();}
  function richInput(doc){richOptions?.onChange?.(doc);mention.updateRich();}

  useLayoutEffect(() => {
    growComposer(inputRef.current);
  }, [inputRef, value]);

  function handleChange(text,caret) {
    onChange(text);
    growComposer(inputRef.current);
    mention.update(text,caret);
  }
  function handleKey(event) {
    if (event.nativeEvent.isComposing || event.nativeEvent.keyCode===229 || isComposerComposing(inputRef.current) || format.handleKey(event) || mention.handleKey(event)) return;
    if (event.key === 'Enter' && !event.shiftKey && (!isTouchLayout()||event.ctrlKey||event.metaKey) && (!inputRef.current?.rich||!inputRef.current.isStructural()||event.ctrlKey||event.metaKey)) {
      event.preventDefault();
      if (!sendDisabled && !disabled && inputRef.current) onSend();
    }
  }
  function openEmoji(event) {
    const width = 352, height = 450, margin = 16;
    const viewport = visibleViewport();
    if (isTouchLayout()) {
      inputRef.current?.blur();
      setEmojiPosition({top:viewport.top + margin,left:margin});
    } else {
      const rect = event.currentTarget.getBoundingClientRect();
      setEmojiPosition({top:rect.top-height-margin,
        left:Math.max(margin,Math.min(rect.left+rect.width/2-width/2,window.innerWidth-width-margin))});
    }
  }
  function insertEmoji(emoji) {
    const input = inputRef.current;
    if (!input || input.disabled || isComposerComposing(input)) return;
    if(input.rich){input.insertRichText(emoji);mention.close();if(!isTouchLayout())input.focus();return;}
    const start = input.selectionStart, end = input.selectionEnd;
    const text = input.value.slice(0,start)+emoji+input.value.slice(end);
    const caret = start + emoji.length;
    if (!isTouchLayout()) input.focus({preventScroll:true});
    // Commit the insertion and its caret once. A later selection belongs
    // to the user, including when the draft text itself has not changed yet.
    applyComposerEdit(input,text,caret);
    onChange(text);
    mention.close();
    growComposer(input);
  }
  function insertGiphyLink(url) {
    if(disabled||!parseGiphyPermalink(url))return false;
    const input=inputRef.current;
    if(!input||input.disabled||isComposerComposing(input))return false;
    if(input.rich){
      if(!input.insertRichLink?.(url))return false;
      mention.close();
      if(!isTouchLayout())input.focus();
      return true;
    }
    const start=input.selectionStart,end=input.selectionEnd;
    const before=input.value.slice(0,start),after=input.value.slice(end);
    const link=(before&&!/\s$/u.test(before)?' ':'')+url+(after&&!/^\s/u.test(after)?' ':'');
    const text=before+link+after;
    if(!isTouchLayout())input.focus({preventScroll:true});
    applyComposerEdit(input,text,start+link.length);
    onChange(text);mention.close();growComposer(input);
    return true;
  }
  function changeFile(event) {
    const files = Array.from(event.target.files||[]);
    event.target.value = '';
    if (files.length && !disabled && !attachmentDisabled) onFile(files);
  }
  function drop(event) {
    if (!onDropFile || !event.dataTransfer?.files?.length) return;
    event.preventDefault();
    event.stopPropagation();
    if (!disabled && !attachmentDisabled) onDropFile(Array.from(event.dataTransfer.files));
  }
  function paste(event) {
    const accept=onDropFile||onFile;
    if (!accept) return;
    const files = Array.from(event.clipboardData?.items || []).filter(item=>item.type.startsWith('image/')).map(item=>item.getAsFile()).filter(Boolean);
    if (!files.length) return;
    // The main chat's document-level paste handler must never take a thread attachment.
    event.preventDefault();
    event.stopPropagation();
    if (!disabled && !attachmentDisabled) accept(files);
  }
  function submit(event) {
    event.preventDefault();
    if (!disabled && !sendDisabled && inputRef.current && !isComposerComposing(inputRef.current)) onSend();
  }

  return <div className={styles.wrap} data-composer={scope} onDragOver={event => {
    if (onDropFile && event.dataTransfer?.types?.includes('Files')) event.preventDefault();
  }} onDrop={drop} onPaste={paste}>
    <form onSubmit={submit}>
      {children}
      {(pendingMedia||uploading)&&<div className={styles.mediaPreviewGroup}>
        {stagedAttachments.map((item,index)=><PendingPreview key={item.id} item={item}
          disabled={disabled||attachmentDisabled||uploading} rich={mode.rich}
          onMove={stagedAttachments.length>1&&onMoveMedia?delta=>onMoveMedia(item.id,delta):null}
          canMoveLeft={index>0} canMoveRight={index<stagedAttachments.length-1}
          onInsert={()=>inputRef.current?.insertRichImage?.(item.id)}
          onRemove={()=>{inputRef.current?.removeRichImage?.(item.id);onRemoveMedia(item.id);}}/>)}
        {uploading&&<span role="status">{tr('Загрузка…')}</span>}
      </div>}
      <FormattingToolbar format={format} mode={mode} />
      <div className={styles.row} data-composer-row="">
        <button type="button" className={styles.attachBtn} title={tr('Прикрепить файл')} aria-label={tr('Прикрепить файл')}
          onClick={()=>fileRef.current?.click()} disabled={disabled || attachmentDisabled}>
          <svg width="22" height="22" viewBox="0 0 24 24" fill="none" stroke="currentColor"
            strokeWidth="1.5" strokeLinecap="round" strokeLinejoin="round">
            <path d="M21.44 11.05l-9.19 9.19a6 6 0 01-8.49-8.49l9.19-9.19a4 4 0 015.66 5.66L9.41 17.41a2 2 0 01-2.83-2.83l8.49-8.48" />
          </svg>
        </button>
        <input ref={fileRef} type="file" multiple accept={ATTACHMENT_ACCEPT} hidden onChange={changeFile} disabled={disabled || attachmentDisabled} />
        <div className={styles.inputArea}>
          <MentionSuggestions composer={mention} />
          <ComposerInput attachments={stagedAttachments} mode={mode} inputRef={inputRef} className={styles.textarea}
            ariaProps={mention.inputProps} disabled={disabled} placeholder={placeholder} value={value}
            onInput={handleChange} onRichInput={richInput} onRichSelection={richSelection} onLimit={format.onLimit} onKeyDown={handleKey} onClick={mention.update} onBlur={mention.close} />
          <FormattingToggle format={format} />
          <button type="button" className={styles.emojiBtn} onClick={openEmoji} disabled={disabled} title={tr('Эмодзи')} aria-label={tr('Эмодзи')}>
            <svg width="20" height="20" viewBox="0 0 24 24" fill="none" stroke="currentColor"
              strokeWidth="1.5" strokeLinecap="round" strokeLinejoin="round">
              <circle cx="12" cy="12" r="10" /><path d="M8 14s1.5 2 4 2 4-2 4-2" />
              <line x1="9" y1="9" x2="9.01" y2="9" /><line x1="15" y1="9" x2="15.01" y2="9" />
            </svg>
          </button>
        </div>
        <button type="submit" className={styles.sendBtn} title={tr('Отправить')} aria-label={tr('Отправить')}
          onPointerDown={event=>{if(isComposerFocused(inputRef.current))event.preventDefault();}}
          disabled={disabled || sendDisabled || (mode.rich&&(!mode.RichComponent||mode.richError))}>
          <svg width="20" height="20" viewBox="0 0 24 24" fill="none" stroke="currentColor"
            strokeWidth="2" strokeLinecap="round" strokeLinejoin="round"><path d="M5 12h14M12 5l7 7-7 7" /></svg>
        </button>
      </div>
    </form>
    {emojiPosition && <QuickEmojiBar key={scope} position={emojiPosition} onSelect={insertEmoji} onClose={()=>setEmojiPosition(null)}
      gifDisabled={disabled || attachmentDisabled || uploading} onGiphyLink={insertGiphyLink} onGif={file=>{
        if(!disabled && !attachmentDisabled && !uploading)onFile?.([file]);
      }}/>}
  </div>;
}
