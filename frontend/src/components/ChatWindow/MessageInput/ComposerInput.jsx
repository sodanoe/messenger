import { useLayoutEffect } from 'react';
import { setComposerComposing } from '../../../utils/composerInput';
import { growComposer } from '../../../utils/composerGeometry';

// Keep one active editor and the same Markdown offsets regardless of mode.
// The timeline is uncontrolled; the thread and inline edit are controlled.
export default function ComposerInput({inputRef,mode,value,placeholder,disabled,
  ariaProps,className,onInput,onKeyDown,onClick,onBlur}) {
  useLayoutEffect(()=>{
    if(mode.visual || !mode.snapshot || !inputRef.current)return;
    const input=inputRef.current;
    growComposer(input);
    input.setSelectionRange(mode.snapshot.start,mode.snapshot.end);
    if(mode.snapshot.focus)input.focus({preventScroll:true});
  },[mode.visual,mode.snapshot,inputRef]);
  const VisualComposer=mode.Component;
  if(mode.visual && VisualComposer) return <VisualComposer inputRef={inputRef} value={value}
    snapshot={mode.snapshot} placeholder={placeholder} disabled={disabled} ariaProps={ariaProps}
    onInput={onInput} onKeyDown={onKeyDown} onClick={onClick} onBlur={onBlur}/>;
  function handle(event) {
    onInput(event.currentTarget.value,event.currentTarget.selectionStart);
  }
  return <textarea {...ariaProps} ref={inputRef} rows={1} className={className}
    disabled={disabled} aria-label={placeholder} placeholder={placeholder}
    {...(value===undefined?{defaultValue:mode.snapshot?.value ?? '',onInput:handle}:{value,onChange:handle})}
    onKeyDown={onKeyDown} onClick={event=>onClick?.(event.currentTarget.value,event.currentTarget.selectionStart)}
    onCompositionStart={event=>setComposerComposing(event.currentTarget,true)}
    onCompositionEnd={event=>setComposerComposing(event.currentTarget,false)}
    onBlur={event=>{setComposerComposing(event.currentTarget,false);onBlur?.();}}/>;
}
