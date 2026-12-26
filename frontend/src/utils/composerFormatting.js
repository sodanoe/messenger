// The editor stores plain Markdown, not HTML. Selection offsets are the
// textarea's UTF-16 offsets; the API still validates message length and content.
import { linkRanges } from './messageMarkup.js';

const INLINE = { bold: '**', italic: '_', strike: '~~', code: '`' };

function replace(value, start, end, text, from = 0, to = text.length) {
  return { value: value.slice(0, start) + text + value.slice(end), start: start + from, end: start + to };
}

function inline(value, start, end, marker) {
  const selected = value.slice(start, end);
  const leading = selected.match(/^\s*/u)[0].length;
  const trailing = selected.match(/\s*$/u)[0].length;
  if (selected && leading === selected.length) {
    return replace(value, start, end, selected + marker + marker, selected.length + marker.length, selected.length + marker.length);
  }
  start += leading;
  end -= trailing;
  const body = value.slice(start, end);
  if (body && body.startsWith(marker) && body.endsWith(marker) && body.length >= 2 * marker.length) {
    return replace(value, start, end, body.slice(marker.length, -marker.length));
  }
  if (start >= marker.length && value.slice(start - marker.length, start) === marker && value.slice(end, end + marker.length) === marker) {
    return replace(value, start - marker.length, end + marker.length, body);
  }
  // Selection may be inside several nested styles. Toggle the requested
  // enclosing marker without disturbing the other styles or the selection.
  const markers=['**','__','~~','*','_','`'];
  if (body) {
    let left=start,right=end;
    for(let depth=0;depth<markers.length;depth++){
      const enclosing=markers.find(m=>left>=m.length && value.slice(left-m.length,left)===m && value.slice(right,right+m.length)===m);
      if(!enclosing) break;
      if(enclosing===marker) return {value:value.slice(0,left-marker.length)+value.slice(left,right)+value.slice(right+marker.length),
        start:start-marker.length,end:end-marker.length};
      left-=enclosing.length;right+=enclosing.length;
    }
  }
  // Inline style markers cannot span separate rendered blocks. Wrap every
  // selected nonblank line, keeping whitespace and CRLF exactly as entered.
  if (/[\r\n]/.test(body)) {
    const text = body.split(/(\r?\n)/).map((line, i) => {
      if (i % 2 || !line.trim()) return line;
      return line.replace(/^(\s*)(.*?)(\s*)$/u, (_, left, middle, right) => left + marker + middle + marker + right);
    }).join('');
    return replace(value, start, end, text);
  }
  return replace(value, start, end, marker + body + marker, marker.length, marker.length + body.length);
}

function fence(value, start, end) {
  const body = value.slice(start, end);
  // The supported renderer uses triple backticks, so don't construct an
  // ambiguous nested fence. Preserve the user's source unchanged instead.
  if (body.includes('```')) return { value, start, end };
  const prefix = start && value[start - 1] !== '\n' ? '\n' : '';
  const suffix = end < value.length && value[end] !== '\n' ? '\n' : '';
  const opening = prefix + '```\n';
  const closing = (body.endsWith('\n') ? '' : '\n') + '```' + suffix;
  return replace(value, start, end, opening + body + closing, opening.length, opening.length + body.length);
}

function list(value, start, end, ordered) {
  const first = start === 0 ? 0 : value.lastIndexOf('\n', start - 1) + 1;
  // Don't select the next line when the selection ends exactly at its start.
  const last = value.indexOf('\n', end > start && value[end - 1] === '\n' ? end - 1 : end);
  const finish = last < 0 ? value.length : last;
  const lines = value.slice(first, finish).split('\n');
  const current = ordered ? /^(\s*)\d{1,9}[.)][ \t]+/u : /^(\s*)[-+*][ \t]+/u;
  const either = /^(\s*)(?:[-+*]|\d{1,9}[.)])[ \t]+/u;
  const remove = lines.some(line => line.trim()) && lines.every(line => !line.trim() || current.test(line));
  let number = 0;
  const text = lines.map(line => {
    if (!line.trim() && lines.length > 1) return line;
    if (remove) return line.replace(current, '$1');
    const clean = line.replace(either, '$1');
    return clean.replace(/^[ \t]*/u, indent => indent + (ordered ? `${++number}. ` : '- '));
  }).join('\n');
  if (start === end) return replace(value, first, finish, text, text.length, text.length);
  return replace(value, first, finish, text);
}

export function formatSelection(value, start, end, action, linkLabel = 'link text') {
  start = Math.max(0, Math.min(value.length, start));
  end = Math.max(start, Math.min(value.length, end));
  if (action === 'block' || (action === 'code' && /[\r\n`]/.test(value.slice(start, end)))) return fence(value, start, end);
  if (Object.hasOwn(INLINE, action)) {
    if (action !== 'code') {
      const destination=linkRanges(value).find(link=>start>=link.urlStart && end<=link.urlEnd);
      if(destination) return inline(value,destination.start,destination.end,INLINE[action]);
    }
    return inline(value,start,end,INLINE[action]);
  }
  if (action === 'ul' || action === 'ol') return list(value, start, end, action === 'ol');
  if (action === 'link') {
    const existing = linkRanges(value).find(link=>start>=link.start && end<=link.end);
    if(existing) return {value,start:existing.urlStart,end:existing.urlEnd};
    const selected = value.slice(start, end);
    // The safe renderer intentionally rejects nested labels and raw newlines.
    if (/[[\]\r\n]/u.test(selected)) return { value, start, end };
    const trimmed = selected.trim();
    const left = trimmed ? selected.match(/^\s*/u)[0] : selected;
    const right = trimmed ? selected.match(/\s*$/u)[0] : '';
    const label = trimmed || linkLabel;
    const prefix = `${left}[${label}](`;
    const url = 'https://';
    return replace(value, start, end, prefix + url + ')' + right,
      trimmed ? prefix.length : left.length + 1,
      trimmed ? prefix.length + url.length : left.length + 1 + label.length);
  }
  return { value, start, end };
}
