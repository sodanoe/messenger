import { useState, useRef, useMemo, useCallback, useLayoutEffect, useEffect } from 'react';
import { useLanguage } from '../../../i18n';
import { useInterfaceStyle } from '../../../store/interfaceStyle';
import { fmtDay, normalizeDate } from '../../../utils/format';
import { startsSenderGroup } from '../../../utils/chatPresentation';
import { anchorAt, layoutRows, windowFor, DIVIDER } from './historyLayout';

const workspaceEstimate = row => row.showSender ? 68 : 40;

export function useHistoryWindow(messages, hasMore, matchId, tailRequest, jumpNonce) {
  const wrapRef = useRef(null);
  const itemsRef = useRef(null);
  const applied = useRef(null);
  const pinned = useRef(true);
  const pin = useCallback(() => {
    const box = wrapRef.current;
    if (!box || !pinned.current) return;
    box.scrollTop = box.scrollHeight;
    applied.current = box.scrollTop;
  }, []);
  const [height, setHeight] = useState(750);
  const mode = useInterfaceStyle(s => s.mode);
  const [measured, setMeasured] = useState(() => ({ mode, heights: new Map() }));
  // A different layout invalidates off-screen measurements without
  // changing the current message anchor or remounting the conversation.
  const heights = useMemo(() => measured.mode === mode ? measured.heights : new Map(), [measured, mode]);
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
  const layout = useMemo(() => layoutRows(rows, heights, hasMore, mode === "workspace" ? workspaceEstimate : undefined), [rows, heights, hasMore, mode]);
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
        if (size > 0) updates.push([id, mode === "workspace" ? { size, groupStart: target.dataset.groupStart === "1" } : size]);
      }
      if (!updates.length) return;
      setMeasured(previous => {
        const before = previous.mode === mode ? previous.heights : new Map();
        let next = before;
        for (const [id, value] of updates) {
          const old = before.get(id);
          if (old === value || (mode === 'workspace' && old?.size === value.size && old?.groupStart === value.groupStart)) continue;
          if (next === before) next = new Map(before);
          next.set(id, value);
        }
        return previous.mode === mode && next === before ? previous : { mode, heights: next };
      });
    });
    observer.observe(box);
    box.addEventListener("load", pin, true);
    for (const item of itemsRef.current.children) observer.observe(item);
    return () => {
      observer.disconnect();
      box.removeEventListener("load", pin, true);
    };
  }, [rows, first, end, pin, mode]);

  function scroll(box) {
    const expected = applied.current;
    applied.current = null;
    if (expected !== null && Math.abs(expected - box.scrollTop) < 1) return false;
    const bottom = box.scrollHeight - box.clientHeight - box.scrollTop <= 48;
    pinned.current = bottom;
    setAnchor(bottom ? null : anchorAt(layout, box.scrollTop));
    return true;
  }

  return { wrapRef, itemsRef, away: Boolean(anchor), before, after,
    visibleRows: rows.slice(first, end), scroll, jump, highlight, tail };
}
