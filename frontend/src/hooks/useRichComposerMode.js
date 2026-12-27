import { useEffect,useRef,useState } from 'react';
import toast from 'react-hot-toast';
import { tr } from '../i18n';
import { blankRich,RICH_FORMAT } from '../utils/richContent';
import { isComposerComposing,isComposerFocused } from '../utils/composerInput';
import { isTouchLayout } from '../utils/viewport';
import { useComposerMode } from './useComposerMode';

/** Rich format is separate from the legacy visual Markdown projection. A
 * nonempty Markdown draft is never migrated implicitly. */
export function useRichComposerMode(inputRef,options){
  const legacy=useComposerMode(inputRef);
  const {draft,enabled,onChange,onSwitch,onDiscard,legacyContent='',fixed=false}=options||{};
  const [component,setComponent]=useState(null),[error,setError]=useState(false),[reload,setReload]=useState(0);
  const [returnSnapshot,setReturnSnapshot]=useState(null);
  const pending=useRef(false),mounted=useRef(true);
  useEffect(()=>{mounted.current=true;return()=>{mounted.current=false;};},[]);
  const isRich=Boolean(draft&&draft.active!==false);
  // A reload can reveal a stored rich draft before the editor asset loads.
  useEffect(()=>{
    if(!isRich||draft?.format!==RICH_FORMAT||component)return;
    let active=true;
    import('../components/ChatWindow/MessageInput/RichComposer').then(module=>{
      if(active)setComponent(()=>module.default);
    }).catch(()=>{if(active)setError(true);});
    return()=>{active=false;};
  },[isRich,draft?.format,component,reload]);
  const toggle=async()=>{
    if(fixed||pending.current)return;
    const input=inputRef.current;
    if(input&&(input.disabled||isComposerComposing(input)))return;
    if(isRich){
      if(draft.format!==RICH_FORMAT){
        if(!window.confirm(tr('Удалить повреждённый форматированный черновик?')))return;
        onDiscard?.();
      }else onSwitch?.(false);
      setReturnSnapshot({value:legacyContent,start:legacyContent.length,end:legacyContent.length,focus:!isTouchLayout()||isComposerFocused(input)});
      return;
    }
    if(!enabled&&!draft)return legacy.toggle();
    // Existing rich and Markdown slots are independent. Switch the active
    // slot, never reinterpret or erase the text in the other one.
    if(!input)return;
    pending.current=true;
    try{
      const Editor=(await import('../components/ChatWindow/MessageInput/RichComposer')).default;
      if(!mounted.current||inputRef.current!==input||input.disabled||isComposerComposing(input))return;
      setComponent(()=>Editor);legacy.reset();
      setReturnSnapshot({focus:!isTouchLayout()||isComposerFocused(input)});
      setError(false);if(draft?.format===RICH_FORMAT)onSwitch?.(true);else onChange?.(blankRich());
    }catch{if(mounted.current)toast.error(tr('Не удалось открыть визуальный режим. Markdown доступен.'));}
    finally{pending.current=false;}
  };
  if(isRich)return {...legacy,visual:true,rich:true,RichComponent:component,richDraft:draft,
    loading:!component&&!error&&draft.format===RICH_FORMAT,richError:error||draft.format!==RICH_FORMAT,
    fixed,snapshot:returnSnapshot||{focus:fixed||!isTouchLayout()}, toggle,reload:()=>{setError(false);setReload(v=>v+1);}};
  return {...legacy,toggle,rich:false,richEnabled:enabled||Boolean(draft),fixed,...(returnSnapshot&&!legacy.visual?{snapshot:returnSnapshot}:{})};
}
