import { useState, useRef, useMemo, useCallback, useLayoutEffect, useEffect } from 'react';
import { useLanguage } from '../../../i18n';
import { fmtDay, normalizeDate } from '../../../utils/format';
import { startsSenderGroup } from '../../../utils/chatPresentation';
import { anchorAt, layoutRows, windowFor, DIVIDER } from './historyLayout';

export function useHistoryWindow(messages, hasMore, matchId, tailRequest, jumpNonce) {
  const wrapRef = useRef(null);
  const itemsRef = useRef(null);
  const applied = useRef(null);
  const pinned = useRef(true);
  const pinnedGeometry = useRef(null);
  const pin = useCallback(() => {
    const box = wrapRef.current;
    if (!box || !pinned.current) return;
    box.scrollTop = box.scrollHeight;
    applied.current = box.scrollTop;
    pinnedGeometry.current = { height: box.scrollHeight, client: box.clientHeight };
  }, []);
  const [height, setHeight] = useState(750);
  const [heights, setHeights] = useState(() => new Map());
  const [anchor, setAnchor] = useState(null);
  const [highlight, setHighlight] = useState(null);
  const language = useLanguage();
  const rows = useMemo(() => {
    let last = null, previous = null;
    const result = [];
    for (const message of messages) {
      const current = new Date(normalizeDate(message.created_at)).toDateString();
      const day = current !== last ? fmtDay(message.created_at, language) : null;
      last = current;
      result.push({ message, day, showSender: startsSenderGroup(previous, message) });
      previous = message;
    }
    return result;
  }, [messages, language]);
  const layout = useMemo(() => layoutRows(rows, heights, hasMore), [rows, heights, hasMore]);
  const { first, end, top, before, after } = windowFor(layout, anchor, height);

  const tail = useCallback(() => {
    pinned.current = true;
    setAnchor(null);
    pin();
  }, [pin]);

  useLayoutEffect(() => {
    const frame = requestAnimationFrame(tail);
    return () => cancelAnimationFrame(frame);
  }, [tailRequest, tail]);

  const jump = useCallback(id => {
    if (!layout.byId.has(id)) return false;
    pinned.current = false;
    setAnchor({ id, delta: -Math.round(height / 3), fallback: 0 });
    setHighlight(id);
    return true;
  }, [height, layout.byId]);

  useEffect(() => {
    if (!highlight) return;
    const timer = setTimeout(() => setHighlight(null), 1200);
    return () => clearTimeout(timer);
  }, [highlight]);

  useEffect(() => {
    if (!matchId) return;
    const frame = requestAnimationFrame(() => {
      pinned.current = false;
      setAnchor({ id: matchId, delta: -Math.round(wrapRef.current.clientHeight / 3), fallback: 0 });
      setHighlight(matchId);
    });
    return () => cancelAnimationFrame(frame);
  }, [matchId, jumpNonce]);

  // Keep the first visible message in place as rows before it resize or are prepended.
  useLayoutEffect(() => {
    const box = wrapRef.current;
    if (!anchor) {
      pin();
      return;
    }
    let target = top;
    // Use real DOM positions before ResizeObserver has reported new rows.
    if (anchor) {
      const row = box.querySelector('[data-msg-id="' + anchor.id + '"]');
      if (row && top > 0) {
        target = box.scrollTop + row.getBoundingClientRect().top - box.getBoundingClientRect().top + anchor.delta;
      }
    }
    if (Math.abs(box.scrollTop - target) < 0.5) return;
    const old = box.scrollTop;
    box.scrollTop = target;
    if (box.scrollTop !== old) applied.current = box.scrollTop;
  }, [anchor, top, layout, height, first, end, pin]);

  useLayoutEffect(() => {
    const box = wrapRef.current;
    const observer = new ResizeObserver(entries => {
      pin();
      const updates = [];
      for (const { target } of entries) {
        if (!target.isConnected) continue;
        if (target === box) {
          setHeight(box.clientHeight);
          continue;
        }
        const id = Number(target.dataset.rowId);
        const size = target.getBoundingClientRect().height - (target.dataset.day ? DIVIDER : 0);
        if (size > 0) updates.push([id, { size, groupStart: target.dataset.groupStart === "1" }]);
      }
      if (!updates.length) return;
      setHeights(previous => {
        let next = previous;
        for (const [id, value] of updates) {
          const old = previous.get(id);
          if (old?.size === value.size && old?.groupStart === value.groupStart) continue;
          if (next === previous) next = new Map(previous);
          next.set(id, value);
        }
        return next;
      });
    });
    observer.observe(box);
    box.addEventListener("load", pin, true);
    for (const item of itemsRef.current.children) observer.observe(item);
    return () => {
      observer.disconnect();
      box.removeEventListener("load", pin, true);
    };
  }, [rows, first, end, pin]);

  function scroll(box) {
    const expected = applied.current;
    applied.current = null;
    // A scroll event can be delivered after a virtual spacer or a late image
    // has resized the scrolling area but before the next measurement effect.
    // In that case the old programmatic offset isn't a user scroll away.
    const previous = pinnedGeometry.current;
    if (pinned.current && previous &&
        (previous.height !== box.scrollHeight || previous.client !== box.clientHeight)) {
      pin();
      return false;
    }
    if (expected !== null && Math.abs(expected - box.scrollTop) < 1) return false;
    const bottom = box.scrollHeight - box.clientHeight - box.scrollTop <= 48;
    pinned.current = bottom;
    setAnchor(bottom ? null : anchorAt(layout, box.scrollTop));
    return true;
  }

  return { wrapRef, itemsRef, away: Boolean(anchor), before, after,
    visibleRows: rows.slice(first, end), scroll, jump, highlight, tail };
}
