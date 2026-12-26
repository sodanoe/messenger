function safeHref(value) {
  if (!/^(?:https?:\/\/[^/?#]|mailto:[^/?#])/i.test(value) || /[\s\p{Cc}<>"\\]/u.test(value)) return null;
  try {
    const url = new URL(value);
    if (url.protocol === 'mailto:') return /%0[ad]/i.test(value) ? null : url.href;
    return ['https:', 'http:'].includes(url.protocol) && !url.username && !url.password ? url.href : null;
  } catch {
    return null;
  }
}

const INLINE = [
  /`([^`\r\n]+)`|`[^`\r\n]*(?=\r?\n|$)/,
  /!?\[([^[\]\r\n]*)\]\(([^()\r\n]*(?:\([^()\r\n]*\)[^()\r\n]*)*)\)/,
  /<[a-z][\w-]*\s[^<>\r\n]*>/,
  /(?:https?:\/\/|www\.|mailto:)[^\s<>"`]+/,
  /@\{[^{}\r\n]{1,64}\}|:[a-z0-9_]+:/,
  /\*\*|__|~~|[*_]/,
].map(pattern => pattern.source).join('|');
const STYLES = { '**': 'strong', '__': 'strong', '*': 'em', '_': 'em', '~~': 'del' };
const WORD = /[\p{L}\p{N}_]/u;

function bareLink(raw, marker) {
  let length = raw.length;
  while (/[.,!?:;'”]/.test(raw[length - 1])) length--;
  if (marker && raw.endsWith(marker, length)) length -= marker.length;
  if (raw[length - 1] === ')' && !raw.includes('(')) length--;
  const text = raw.slice(0, length);
  const href = safeHref(/^www\./i.test(text) ? `https://${text}` : text);
  return href && { type: 'link', text, href };
}

export function inlineTokens(text) {
  const tokens = [];
  const open = [];
  const pattern = new RegExp(INLINE, 'gi');
  let last = 0;
  let match;
  while ((match = pattern.exec(text))) {
    const [raw, code, label, target] = match;
    const start = match.index;
    const before = text[start - 1] || '';
    const previous = open.at(-1);
    let token;
    if (code != null) {
      token = { type: 'code', text: code };
    } else if (raw.startsWith('<') || raw.startsWith('`')) {
      token = { type: 'literal', text: raw };
    } else if (label != null) {
      const href = !raw.startsWith('!') && label.trim() && safeHref(target);
      token = href ? { type: 'link', text: label, href } : { type: 'literal', text: raw };
    } else if (STYLES[raw]) {
      const after = text[pattern.lastIndex] || '';
      if (before === raw[0] || after === raw[0]) continue;
      if (previous?.marker === raw && /\S/.test(before) && !WORD.test(after)) {
        if (start > last) tokens.push(text.slice(last, start));
        const children = tokens.splice(previous.index + 1);
        tokens[previous.index] = { type: STYLES[raw], children };
        open.pop();
        last = pattern.lastIndex;
        continue;
      }
      if (before === '@' || WORD.test(before) || !/\S/.test(after) || open.some(item => item.marker === raw)) continue;
      token = raw;
    } else {
      if (raw.startsWith('@') || raw.startsWith(':') || /[\p{L}\p{N}@/]/u.test(before)) continue;
      token = bareLink(raw, previous?.marker);
      if (!token) continue;
      pattern.lastIndex = start + token.text.length;
    }
    if (start > last) tokens.push(text.slice(last, start));
    if (typeof token === 'string') open.push({ marker: raw, index: tokens.length });
    tokens.push(token);
    last = pattern.lastIndex;
  }
  if (last < text.length) tokens.push(text.slice(last));
  return tokens;
}

export function messageBlocks(text) {
  const blocks = [];
  const lines = text.split(/\r?\n/);
  for (const line of lines) {
    const item = /^(?:[-+*]|(\d{1,9})[.)])[ \t]+(\S.*)$/.exec(line);
    const type = !item ? 'text' : item[1] ? 'ol' : 'ul';
    if (blocks.at(-1)?.type !== type) {
      blocks.push({ type, lines: [], start: item?.[1] && Number(item[1]) });
    }
    blocks.at(-1).lines.push(item ? item[2] : line);
  }
  return blocks;
}

export function splitCodeBlocks(text) {
  if (!text) return [];
  const segments = [];
  let last = 0;
  for (const match of text.matchAll(/```(?:(\w*)\r?\n)?([\s\S]*?)(?:```|$)/g)) {
    if (match.index > last) segments.push({ type: 'text', content: text.slice(last, match.index) });
    segments.push({ type: 'code', lang: (match[1] || '').toLowerCase(), content: match[2].replace(/\r?\n$/, '') });
    last = match.index + match[0].length;
  }
  if (last < text.length) segments.push({ type: 'text', content: text.slice(last) });
  return segments;
}
