// The virtual estimates describe unmounted space; mounted rows are measured
// from the actual viewport. Keep a signed offset (negative inside a divider).
export function visibleHistoryAnchor(box, selector, idKey) {
  if (!box || !box.clientHeight) return null;
  const top = box.getBoundingClientRect().top + box.clientTop;
  const bottom = top + box.clientHeight;
  for (const row of box.querySelectorAll(selector)) {
    const rect = row.getBoundingClientRect();
    if (rect.bottom <= top + 0.5 || rect.top >= bottom - 0.5) continue;
    const id = Number(row.dataset[idKey]);
    if (Number.isSafeInteger(id) && id > 0) {
      return { id, delta: top - rect.top, fallback: box.scrollTop, kind: 'dom' };
    }
  }
  return null;
}

export function historyAnchorTarget(box, selector, anchor) {
  if (!anchor || !Number.isSafeInteger(anchor.id)) return null;
  const row = box.querySelector(selector(anchor.id));
  if (!row) return null;
  const rect=row.getBoundingClientRect();
  // If the anchored row itself shrank, its previously visible offset may
  // no longer exist. Keep the nearest surviving pixel of that same row.
  const delta=anchor.kind==='dom'&&anchor.delta>=0
    ? Math.min(anchor.delta,Math.max(0,rect.bottom-rect.top-1)) : anchor.delta;
  return box.scrollTop + rect.top - box.getBoundingClientRect().top - box.clientTop + delta;
}

export function boundedScrollTop(box, target) {
  return Math.max(0, Math.min(target, Math.max(0, box.scrollHeight - box.clientHeight)));
}

// A shrinking image or enlarged viewport can force the browser to the new
// maximum without any native input. That is not deliberate tail arrival.
export function historyWasClamped(box, previousTop) {
  const max=Math.max(0,box.scrollHeight-box.clientHeight);
  return previousTop!=null&&previousTop>max+0.5&&Math.abs(box.scrollTop-max)<1;
}
