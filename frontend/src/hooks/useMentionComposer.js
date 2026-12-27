import { useEffect, useId, useState } from 'react';
import { findMentionQuery, findRichMentionQuery, insertMention, mentionSuggestions } from '../services/mentions';
import { applyComposerEdit, isComposerComposing } from '../utils/composerInput';

export function useMentionComposer(chatId, contextKey, inputRef, onInsert) {
  const listId = useId();
  const [match, setMatch] = useState(null);
  const [result, setResult] = useState(null);
  const [index, setIndex] = useState(0);
  const active = match?.contextKey === contextKey ? match : null;
  const requestKey = active ? `${chatId}:${contextKey}:${active.braced}:${active.query}` : null;
  const items = result?.key === requestKey ? result.items : [];

  function update(value, caret) {
    const next = findMentionQuery(value, caret);
    setMatch(previous => {
      if (!next) return null;
      if (previous?.contextKey === contextKey && previous?.start === next.start && previous.end === next.end && previous.query === next.query && previous.braced === next.braced) return previous;
      return { ...next, contextKey };
    });
  }
  function updateRich() {
    const context=inputRef.current?.getMentionContext?.();
    const next=context&&findRichMentionQuery(context.text,context.caret);
    setMatch(previous=>{
      if(!next)return null;
      if(previous?.contextKey===contextKey&&previous.richContext?.position===context.position&&previous.richContext?.start===context.start&&
        previous.richContext?.text===context.text&&previous.query===next.query&&previous.braced===next.braced)return previous;
      return {...next,contextKey,richContext:context};
    });
  }
  function close() { setMatch(null); setResult(null); }
  useEffect(() => {
    if (!requestKey || !chatId) return;
    const controller = new AbortController();
    const timer = setTimeout(async () => {
      try {
        const members = await mentionSuggestions(chatId, active.query, controller.signal, !active.braced);
        if (!controller.signal.aborted) { setResult({key:requestKey,items:members || []}); setIndex(members?.[0]?.group ? -1 : 0); }
      } catch { if (!controller.signal.aborted) setResult({key:requestKey,items:[]}); }
    }, 140);
    return () => { clearTimeout(timer); controller.abort(); };
  }, [chatId, requestKey, active?.query, active?.braced]);

  function select(item) {
    if (!active || !inputRef.current) return;
    const el = inputRef.current;
    if(el.disabled || isComposerComposing(el))return;
    if(el.rich){
      if(active.richContext)el.insertRichMention(active.richContext,active,item.token);
      close();return;
    }
    const caret=el.selectionStart;
    const latest=caret===el.selectionEnd ? findMentionQuery(el.value,caret) : null;
    // The suggestion may still be shown while the user moves the caret or
    // replaces the query. Never use a stale source range to change the draft.
    if(!latest || latest.start!==active.start || latest.end!==active.end ||
      latest.query!==active.query || latest.braced!==active.braced) {
      close();
      return;
    }
    const next = insertMention(el.value, latest, item.token);
    el.focus({preventScroll:true});
    // Both textarea and visual editor apply source and selection together.
    // Deferring caret restoration would overwrite any newer user selection.
    applyComposerEdit(el,next.value,next.caret);
    onInsert(next.value);
    close();
  }
  function handleKey(e) {
    if (!active || e.nativeEvent.isComposing) return false;
    if (e.key === 'Escape') { e.preventDefault(); e.stopPropagation(); close(); return true; }
    if (!items.length) return false;
    if (e.key === 'ArrowDown' || e.key === 'ArrowUp') {
      e.preventDefault();
      const direction = e.key === 'ArrowDown' ? 1 : -1;
      setIndex(value => value < 0 ? (direction === 1 ? 0 : items.length - 1) : (value + direction + items.length) % items.length);
      return true;
    }
    if (index >= 0 && ((e.key === 'Enter' && !e.shiftKey) || e.key === 'Tab')) {
      e.preventDefault(); select(items[Math.min(index, items.length - 1)]); return true;
    }
    return false;
  }

  const inputProps = items.length ? {
    'aria-controls': listId, 'aria-autocomplete': 'list',
    'aria-activedescendant': index >= 0 ? `${listId}-${index}` : undefined,
  } : {};
  return { items, listId, inputProps, activeIndex: index, update, updateRich, close, select, handleKey };
}
