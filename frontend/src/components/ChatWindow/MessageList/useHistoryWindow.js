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
  const userScrollUntil = useRef(0);
  const userDragging = useRef(false);
  const settleTimer = useRef(null);
  const hasScrollIntent = useCallback(() =>
    userDragging.current || performance.now() <= userScrollUntil.current, []);
  const pin = useCallback(() => {
    const box = wrapRef.current;
    if (!box || !pinned.current) return;
    // Do not snap during a deliberate wheel, touch, key or scrollbar gesture,
    // including small intermediate moves within the 48px tail tolerance.
    if (hasScrollIntent() && box.scrollHeight - box.clientHeight - box.scrollTop > 0.5) return;
    box.scrollTop = box.scrollHeight;
    applied.current = box.scrollTop;
  }, [hasScrollIntent]);
  const noteUserScroll = useCallback(() => {
    userScrollUntil.current = performance.now() + 1500;
    clearTimeout(settleTimer.current);
    // If the gesture finishes close to the tail, settle after it, not during it.
    settleTimer.current = setTimeout(pin, 1550);
  }, [pin]);
  const startUserDrag = useCallback(() => {
    userDragging.current = true;
    noteUserScroll();
  }, [noteUserScroll]);
  useEffect(() => {
    const endDrag = () => {
      if (!userDragging.current) return;
      userDragging.current = false;
      noteUserScroll();
    };
    const checkButtons = event => {
      if (event.pointerType === 'mouse' && !event.buttons) endDrag();
    };
    window.addEventListener('pointerup', endDrag, true);
    window.addEventListener('pointercancel', endDrag, true);
    window.addEventListener('mouseup', endDrag, true);
    window.addEventListener('pointermove', checkButtons, true);
    window.addEventListener('blur', endDrag);
    return () => {
      clearTimeout(settleTimer.current);
      window.removeEventListener('pointerup', endDrag, true);
      window.removeEventListener('pointercancel', endDrag, true);
      window.removeEventListener('mouseup', endDrag, true);
      window.removeEventListener('pointermove', checkButtons, true);
      window.removeEventListener('blur', endDrag);
    };
  }, [noteUserScroll]);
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
    userScrollUntil.current = 0;
    userDragging.current = false;
    clearTimeout(settleTimer.current);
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
    const bottom = box.scrollHeight - box.clientHeight - box.scrollTop <= 48;
    // Browser layout/image loading can emit several delayed, trusted scroll
    // events even after our last programmatic offset was consumed. Only actual
    // scroll input or an explicit jump can unpin the tail. This keeps the very
    // first unread history at the bottom across React/browser scheduling.
    if (pinned.current && !bottom && !hasScrollIntent()) {
      pin();
      return false;
    }
    if (expected !== null && Math.abs(expected - box.scrollTop) < 1) return false;
    // A native scrollbar/touch gesture can arrive as a series of scroll
    // events with no new wheel event. Keep its grace period through the tail.
    if (hasScrollIntent()) noteUserScroll();
    pinned.current = bottom;
    setAnchor(bottom ? null : anchorAt(layout, box.scrollTop));
    return true;
  }

  return { wrapRef, itemsRef, away: Boolean(anchor), before, after,
    visibleRows: rows.slice(first, end), scroll, noteUserScroll, startUserDrag, jump, highlight, tail };
}
