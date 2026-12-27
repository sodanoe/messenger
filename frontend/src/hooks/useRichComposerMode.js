import { useEffect,useRef,useState } from 'react';
import toast from 'react-hot-toast';
import { tr } from '../i18n';
import { blankRich,richDraft,RICH_FORMAT } from '../utils/richContent';
import { isComposerComposing,isComposerFocused } from '../utils/composerInput';
import { isTouchLayout } from '../utils/viewport';
import { useComposerMode } from './useComposerMode';

const empty=richDraft(blankRich());

/** Empty new composers are rich only after a positive capability check.
 * Opening one must not create a persistent draft or replace legacy text. */
export function useRichComposerMode(inputRef,options){
  const legacy=useComposerMode(inputRef);
  const {draft,enabled,onSwitch,onDiscard,legacyContent='',fixed=false,defer=false}=options||{};
  const stored=Boolean(draft&&draft.active!==false);
  const [opened,setOpened]=useState(()=>stored?{explicit:true,focus:fixed||!isTouchLayout()}:null);
  const [component,setComponent]=useState(null),[error,setError]=useState(false),[reload,setReload]=useState(0);
  const {reset:resetLegacy}=legacy;
  const pending=useRef(false),mounted=useRef(true);
  useEffect(()=>{mounted.current=true;return()=>{mounted.current=false;};},[]);
  const available=enabled&&!fixed&&!draft&&!legacy.visual&&!legacy.loading;
  const automatic=available&&!legacyContent&&!defer;
  // An old empty editor must not reclaim a fallback field after a later
  // capability refresh. A real rich draft stays in its own slot even OFF.
  if(opened&&!stored&&!available)setOpened(null);
  // A restored/activated stored rich draft can enter an already cached editor
  // without going through the lazy loader. The old CodeMirror/textarea
  // handoff is no longer live, even when rich writes are currently OFF.
  if(stored&&(legacy.visual||legacy.loading||legacy.snapshot||legacy.liveSource!==undefined))resetLegacy();
  const isRich=stored||Boolean(available&&opened&&(opened.explicit||!legacyContent));
  // Keep the editable fallback until the lazy chunk is ready. Re-check the
  // live field as well as props: the timeline textarea is uncontrolled.
  useEffect(()=>{
    const restore=stored&&draft.format===RICH_FORMAT&&!component;
    if(error||(!restore&&(!automatic||opened)))return;
    const input=inputRef.current;
    let active=true,afterComposition;
    import('../components/ChatWindow/MessageInput/RichComposer').then(module=>{
      if(!active)return;
      const open=()=>{
        if(!active)return;
        if(!restore){
          if(!input||inputRef.current!==input||input.disabled||input.value||isComposerComposing(input)||pending.current)return;
          setOpened({focus:isComposerFocused(input),explicit:false});
        }else setOpened({focus:fixed||!isTouchLayout(),explicit:true});
        // A later capability fallback must not replay a previous handoff.
        resetLegacy();
        setComponent(()=>module.default);
      };
      if(!restore&&isComposerComposing(input)){
        // A cancelled IME session can leave the field empty without input.
        // Wait for React's composition handler and the final text mutation.
        afterComposition=()=>requestAnimationFrame(open);
        input.addEventListener('compositionend',afterComposition,{once:true});
      }else open();
    }).catch(()=>{if(active)setError(true);});
    return()=>{active=false;if(afterComposition)input.removeEventListener('compositionend',afterComposition);};
  },[stored,draft,component,reload,automatic,opened,error,inputRef,fixed,resetLegacy]);
  const toggle=async()=>{
    if(fixed||pending.current)return;
    const input=inputRef.current;
    if(input&&(input.disabled||isComposerComposing(input)))return;
    if(isRich){
      if(draft&&draft.format!==RICH_FORMAT){
        if(!window.confirm(tr('Удалить повреждённый форматированный черновик?')))return;
        onDiscard?.();
      }else if(draft)onSwitch?.(false);
      setOpened(null);
      resetLegacy({start:legacyContent.length,end:legacyContent.length,focus:!isTouchLayout()||isComposerFocused(input)});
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
      setComponent(()=>Editor);resetLegacy();
      setOpened({focus:!isTouchLayout()||isComposerFocused(input),explicit:true});
      setError(false);if(draft?.format===RICH_FORMAT)onSwitch?.(true);
    }catch{if(mounted.current)toast.error(tr('Не удалось открыть визуальный режим. Markdown доступен.'));}
    finally{pending.current=false;}
  };
  if(isRich){
    const richError=error||Boolean(draft&&draft.format!==RICH_FORMAT);
    return {...legacy,visual:true,rich:true,RichComponent:component,richDraft:draft||empty,
      loading:!component&&!richError,richError,fixed:fixed||Boolean(enabled&&!legacyContent&&!richError&&!defer),
      snapshot:opened||{focus:fixed||!isTouchLayout()},toggle,reload:()=>{setError(false);setReload(v=>v+1);}};
  }
  return {...legacy,toggle,legacyContent,rich:false,richEnabled:enabled||Boolean(draft),fixed:fixed||Boolean(automatic&&!error)};
}
