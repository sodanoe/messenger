// Coordinates in scroll-container pixels. Header, divider and padding match CSS.
export const DIVIDER = 32;
const HEADER = 36;
const ESTIMATE = 78;
const OVERSCAN = 800;

export function layoutRows(rows, heights, hasMore, estimate = ESTIMATE) {
  const offset = [12 + (hasMore ? HEADER : 0)];
  const byId = new Map();
  for (let i = 0; i < rows.length; i++) {
    const { message, day } = rows[i];
    byId.set(message.id, i);
    offset.push(offset[i] + (day ? DIVIDER : 0) + (heights.get(message.id) ?? estimate));
  }
  return { rows, byId, offset, total: offset.at(-1) + 24 };
}

function rowAt(offset, y) {
  let left = 0, right = offset.length - 1;
  while (left < right) {
    const mid = (left + right) >> 1;
    if (offset[mid + 1] <= y) left = mid + 1;
    else right = mid;
  }
  return Math.max(0, Math.min(left, offset.length - 2));
}

function messageTop(layout, index) {
  return layout.offset[index] + (layout.rows[index]?.day ? DIVIDER : 0);
}

export function anchorAt(layout, top) {
  const index = rowAt(layout.offset, top);
  const id = layout.rows[index]?.message.id;
  return { id, delta: top - messageTop(layout, index), fallback: top };
}

export function windowFor(layout, anchor, height) {
  const { offset, rows, total, byId } = layout;
  const index = byId.get(anchor?.id);
  const y = !anchor ? total - height : index == null
    ? anchor.fallback : messageTop(layout, index) + anchor.delta;
  const top = Math.max(0, Math.min(y, total - height));
  const first = rowAt(offset, top - OVERSCAN);
  const end = Math.min(rows.length, rowAt(offset, top + height + OVERSCAN) + 1);
  return { first, end, top, before: offset[first] - offset[0], after: offset.at(-1) - offset[end] };
}
