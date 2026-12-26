import { useEffect, useId, useState } from 'react';
import { findMentionQuery, insertMention, mentionSuggestions } from '../services/mentions';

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
      if (previous?.contextKey === contextKey && previous?.start === next.start && previous.end === next.end && previous.query === next.query) return previous;
      return { ...next, contextKey };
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
    const next = insertMention(el.value, active, item.token);
    onInsert(next.value);
    close();
    requestAnimationFrame(() => { if (inputRef.current === el) { el.focus(); el.setSelectionRange(next.caret, next.caret); } });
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
  return { items, listId, inputProps, activeIndex: index, update, close, select, handleKey };
}
