import { useId, useState } from 'react';
import { tr } from '../i18n';
import { formatSelection } from '../utils/composerFormatting';
import { isTouchLayout } from '../utils/viewport';

export function useFormattingComposer({ inputRef, onChange, isCurrent, disabled = false, onLimit }) {
  const id = useId();
  const [open, setOpen] = useState(() => !isTouchLayout());
  function apply(action) {
    const input = inputRef.current;
    if (!input || input.disabled || disabled || !isCurrent()) return;
    const next = formatSelection(input.value, input.selectionStart, input.selectionEnd, action, tr('Текст ссылки'));
    if ([...next.value].length > 32768) { onLimit?.(); return; }
    if (next.value === input.value && next.start === input.selectionStart && next.end === input.selectionEnd) return;
    input.value = next.value;
    onChange(next.value);
    input.focus({ preventScroll: true });
    input.setSelectionRange(next.start, next.end);
    // React-controlled thread drafts may update after the handler. Never move
    // the caret in a new chat, a changed draft or a different textarea.
    requestAnimationFrame(() => {
      if (isCurrent() && inputRef.current === input && input.value === next.value && document.activeElement === input) {
        input.setSelectionRange(next.start, next.end);
      }
    });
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
  return { id, open, toggle:() => setOpen(value => !value), apply, handleKey, disabled, inputRef };
}
