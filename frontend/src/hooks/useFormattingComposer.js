import { useId, useSyncExternalStore } from 'react';
import { tr } from '../i18n';
import { formatSelection } from '../utils/composerFormatting';
import useAppStore from '../store/useAppStore';
import { readFormattingPreference, writeFormattingPreference, subscribeFormattingPreference } from '../utils/formattingPreference';
import { applyComposerEdit, isComposerComposing } from '../utils/composerInput';

export function useFormattingComposer({ inputRef, onChange, isCurrent, disabled = false, onLimit }) {
  const id = useId();
  const account=useAppStore(state=>state.me?.id);
  const open=useSyncExternalStore(subscribeFormattingPreference,()=>readFormattingPreference(account),()=>false);
  function apply(action) {
    const input = inputRef.current;
    if (!input || input.disabled || isComposerComposing(input) || disabled || !isCurrent()) return;
    if(input.rich){input.focus({preventScroll:true});input.applyRichCommand(action);return;}
    const next = formatSelection(input.value, input.selectionStart, input.selectionEnd, action, tr('Текст ссылки'));
    if ([...next.value].length > 32768) { onLimit?.(); return; }
    if (next.value === input.value && next.start === input.selectionStart && next.end === input.selectionEnd) return;
    input.focus({ preventScroll: true });
    // The source change and selection already commit together; do not
    // restore this action's caret after a newer selection or typing gesture.
    applyComposerEdit(input,next.value,next.start,next.end);
    onChange(next.value);
  }
  function handleKey(event) {
    if (disabled || event.nativeEvent.isComposing || event.altKey || !(event.ctrlKey || event.metaKey)) return false;
    const key = event.key.toLowerCase();
    const action = !event.shiftKey ? ({ b:'bold', i:'italic', k:'link' })[key] : key === 'x' ? 'strike' : null;
    if (!action) return false;
    event.preventDefault();
    apply(action);
    return true;
  }
  return { id, open, toggle:() => writeFormattingPreference(account,!readFormattingPreference(account)), apply, handleKey, disabled, inputRef, onLimit,
    state:action=>inputRef.current?.rich?inputRef.current.markState(action):null };
}
