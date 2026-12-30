import { useLayoutEffect, useRef, useState } from 'react';
import { richRenderable,richDraft,canonicalStringify,isFormattedMessage } from '../../../utils/richContent';
import { richWriteError } from '../../../services/richMessages';
import useRichCapability from '../../../hooks/useRichCapability';
import { tr } from '../../../i18n';
import useAppStore from '../../../store/useAppStore';
import { useFormattingComposer } from '../../../hooks/useFormattingComposer';
import { useMentionComposer } from '../../../hooks/useMentionComposer';
import { useRichComposerMode } from '../../../hooks/useRichComposerMode';
import ComposerInput from './ComposerInput';
import { growComposer } from '../../../utils/composerGeometry';
import { isComposerComposing } from '../../../utils/composerInput';
import { isTouchLayout } from '../../../utils/viewport';
import FormattingToolbar,{FormattingToggle} from '../FormattingToolbar/FormattingToolbar';
import MentionSuggestions from '../MentionSuggestions/MentionSuggestions';
import styles from './InlineMessageEditor.module.css';

export default function InlineMessageEditor({chatId,message,onSave,onCancel}) {
  const [original] = useState(message.content || '');
  const [originalRich]=useState(()=>isFormattedMessage(message)?{
    content_revision:message.content_revision,doc:richRenderable(message),
  }:null);
  const [richValue,setRichValue]=useState(()=>originalRich?.doc?richDraft(originalRich.doc):originalRich?{format:'unavailable-rich-draft',content:original}:null);
  const richEnabled=useRichCapability();

  const [value,setValue] = useState(original);
  const [error,setError] = useState('');
  const [busy,setBusy] = useState(false);
  const inputRef=useRef(null), inFlight=useRef(false), mounted=useRef(true);
  const mode=useRichComposerMode(inputRef,{draft:richValue,enabled:false,fixed:Boolean(originalRich),onChange:doc=>setRichValue(richDraft(doc))});
  const [,bumpSelection]=useState(0);
  const [scope] = useState(()=> {
    const state=useAppStore.getState();
    return {session:state.sessionVersion,chat:state.chatVersion};
  });
  const isCurrent=()=> {
    const state=useAppStore.getState();
    return state.sessionVersion===scope.session && state.chatVersion===scope.chat && state.currentChat?.id===chatId;
  };
  const conflict=originalRich?message.content_revision!==originalRich.content_revision:(message.content || '')!==original;
  const mention=useMentionComposer(chatId,`edit:${scope.session}:${scope.chat}:${message.id}`,inputRef,setValue);
  const format=useFormattingComposer({inputRef,disabled:busy,isCurrent,
    onChange:next=>{setValue(next);mention.close();},onLimit:error=>setError(tr(error?.code==='mention_limit'?'В форматированном сообщении не более 256 упоминаний.':'В сообщении больше 32 768 символов'))});

  useLayoutEffect(()=>{
    mounted.current=true;
    const input=inputRef.current;
    input?.focus({preventScroll:true});
    if(!input?.rich)input?.setSelectionRange(original.length,original.length);
    return ()=>{mounted.current=false;};
  },[original]);
  useLayoutEffect(()=>growComposer(inputRef.current),[value]);

  async function save(){
    if(inFlight.current || !isCurrent() || conflict || isComposerComposing(inputRef.current)) return;
    if(originalRich){
      if(!richEnabled||!originalRich.doc||!richValue?.rich_content)return;
      if(canonicalStringify(richValue.rich_content)===canonicalStringify(originalRich.doc)){onCancel();return;}
      if(!richValue.content.trim()){setError(tr('Введите текст сообщения'));return;}
    }else{
      if(value===original){onCancel();return;}
      if(!value.trim()){setError(tr('Введите текст сообщения'));return;}
      if([...value].length>32768){setError(tr('В сообщении больше 32 768 символов'));return;}
    }
    inFlight.current=true;setBusy(true);setError('');
    try {
      await onSave(originalRich?richValue:value,originalRich||original);
      if(mounted.current && isCurrent())onCancel();
    } catch(e) {
      if(mounted.current && isCurrent())setError(originalRich&&richWriteError(e)?tr(richWriteError(e)):e.message||tr('Не удалось сохранить сообщение'));
    } finally {
      inFlight.current=false;
      if(mounted.current)setBusy(false);
    }
  }
  function handleKey(event){
    if(event.nativeEvent.isComposing || event.nativeEvent.keyCode===229 || isComposerComposing(inputRef.current) || format.handleKey(event) || mention.handleKey(event))return;
    if(event.key==='Escape'){
      event.preventDefault();event.stopPropagation();
      if(!inFlight.current)onCancel();
    } else if(event.key==='Enter' && !event.shiftKey && (!isTouchLayout() || event.ctrlKey || event.metaKey) && (!inputRef.current?.rich||!inputRef.current.isStructural()||event.ctrlKey||event.metaKey)){
      event.preventDefault();save();
    }
  }
  return <form className={styles.editor} aria-label={tr('Редактировать сообщение')} data-inline-editor=""
    onSubmit={event=>{event.preventDefault();save();}} onContextMenu={event=>event.stopPropagation()}
    onPaste={event=>{
      if([...(event.clipboardData?.items || [])].some(item=>item.type.startsWith('image/'))){
        event.preventDefault();event.stopPropagation();
      }
    }}
    onDragOver={event=>{if(event.dataTransfer?.types?.includes('Files')){event.preventDefault();event.stopPropagation();}}}
    onDrop={event=>{if(event.dataTransfer?.files?.length){event.preventDefault();event.stopPropagation();}}}>
    <FormattingToolbar format={format} mode={mode}/>
    <div className={styles.inputRow}>
      <MentionSuggestions composer={mention}/>
      <ComposerInput mode={mode} inputRef={inputRef} value={value} attachments={message.attachments} ariaProps={mention.inputProps}
        placeholder={tr('Редактировать сообщение')} disabled={busy}
        onInput={(text,caret)=>{setValue(text);setError('');mention.update(text,caret);}}
        onRichInput={doc=>{setRichValue(richDraft(doc));setError('');mention.updateRich();}}
        onRichSelection={()=>{bumpSelection(v=>v+1);mention.updateRich();}} onLimit={error=>setError(tr(error?.code==='mention_limit'?'В форматированном сообщении не более 256 упоминаний.':'В сообщении больше 32 768 символов'))}
        onClick={mention.update} onBlur={mention.close} onKeyDown={handleKey}/>
      <FormattingToggle format={format}/>
    </div>
    {originalRich&&!richEnabled&&<p role="status">{tr('Отправка форматированных сообщений пока недоступна на сервере.')}</p>}
    {(conflict || error) && <div role="alert" className={styles.error}>
      {conflict?tr('Сообщение уже изменилось. Отмените и откройте его заново.'):error}
    </div>}
    <div className={styles.actions}>
      <button type="button" onClick={onCancel} disabled={busy}>{tr('Отмена')}</button>
      <button type="submit" className={styles.save} disabled={busy || conflict || (originalRich?(!richEnabled||!richValue?.rich_content||!richValue.content.trim()):!value.trim())}>{tr('Сохранить')}</button>
    </div>
  </form>;
}
