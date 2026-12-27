import { useCallback, useState } from 'react';
import toast from 'react-hot-toast';
import { tr } from '../i18n';
import { isComposerComposing, isComposerFocused } from '../utils/composerInput';
import { isTouchLayout } from '../utils/viewport';

// Initially keep the current Markdown editor; the visual view is opt-in per
// composer. Its editor code is loaded only on first use, with the old field
// still available and editable while the local asset downloads.
export function useComposerMode(inputRef) {
  const [mode,setMode]=useState({visual:false,snapshot:null,Component:null,loading:false});
  const reset=useCallback((snapshot=null)=>setMode(previous=>({
    visual:false,snapshot,Component:previous.Component,loading:false,
  })),[]);
  return {...mode,reset,async toggle() {
    const input=inputRef.current;
    if(!input || input.disabled || mode.loading) return;
    if(isComposerComposing(input)) return;
    let Component=mode.Component;
    if(!Component) {
      setMode(previous=>({...previous,loading:true}));
      try {
        Component=(await import('../components/ChatWindow/MessageInput/VisualComposer')).default;
      } catch {
        if(inputRef.current===input) {
          setMode(previous=>({...previous,loading:false}));
          toast.error(tr('Не удалось открыть визуальный режим. Markdown доступен.'));
        }
        return;
      }
    }
    // Snapshot the latest source after loading. Never overwrite typing or
    // switch a different chat/editor which replaced the original while waiting.
    if(inputRef.current!==input || input.disabled || isComposerComposing(input)) {
      setMode(previous=>({...previous,loading:false,Component}));
      return;
    }
    const snapshot={start:input.selectionStart,end:input.selectionEnd,
      focus:isComposerFocused(input) || !isTouchLayout()};
    // Only the direct CodeMirror -> textarea handoff needs unsaved live text.
    if(!mode.visual)snapshot.value=input.value;
    setMode({visual:!mode.visual,snapshot,Component,loading:false,liveSource:mode.visual?input.value:undefined});
  }};
}
