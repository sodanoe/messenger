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

const MARKDOWN_LINK = /!?\[([^[\]\r\n]*)\]\(([^()\r\n]*(?:\([^()\r\n]*\)[^()\r\n]*)*)\)/;

// Optional quoted title is tooltip text, never part of the navigation URL.
export function linkDestination(target) {
  const match = /^(\S+)(?:[ \t]+(?:"([^"\r\n]*)"|'([^'\r\n]*)'))?$/u.exec(target);
  return match ? { url:match[1], title:match[2] ?? match[3] } : null;
}

export function linkRanges(text) {
  const links = [];
  for (const match of text.matchAll(new RegExp(MARKDOWN_LINK.source,'g'))) {
    if (match[0].startsWith('!')) continue;
    const destination = linkDestination(match[2]);
    if (!destination) continue;
    const labelStart=match.index+1, labelEnd=labelStart+match[1].length;
    const urlStart=labelEnd+2;
    links.push({start:match.index,end:match.index+match[0].length,labelStart,labelEnd,
      urlStart,urlEnd:urlStart+destination.url.length});
  }
  return links;
}

const INLINE = [
  /`([^`\r\n]+)`|`[^`\r\n]*(?=\r?\n|$)/,
  MARKDOWN_LINK,
  /<[a-z][\w-]*\s[^<>\r\n]*>/,
  /(?:https?:\/\/|www\.|mailto:)[^\s<>"`]+/,
  /@\{[^{}\r\n]{1,64}\}|:[a-z0-9_]+:/,
  /\*\*|__|~~|[*_]/,
].map(pattern => pattern.source).join('|');
const STYLES = { '**': 'strong', '__': 'strong', '*': 'em', '_': 'em', '~~': 'del' };
const WORD = /[\p{L}\p{N}_]/u;

function bareLink(raw, stack) {
  let length = raw.length;
  while (/[.,!?:;'”]/.test(raw[length - 1])) length--;
  // A bare URL can be followed by several closing style delimiters. Strip
  // only the longest matching sequence of currently open styles.
  let suffix = '';
  let matchedLength = 0;
  for (const item of [...stack].reverse()) {
    suffix += item.marker;
    if (raw.endsWith(suffix,length)) matchedLength=suffix.length;
  }
  length -= matchedLength;
  if (raw[length - 1] === ')' && !raw.includes('(')) length--;
  const text = raw.slice(0, length);
  const href = safeHref(/^www\./i.test(text) ? `https://${text}` : text);
  return href && { type: 'link', text, href };
}

export function inlineTokens(text, visualRanges) {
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
      visualRanges?.push({from:start+1,to:pattern.lastIndex-1,style:'code'},
        {from:start,to:start+1,hide:true},{from:pattern.lastIndex-1,to:pattern.lastIndex,hide:true});
    } else if (raw.startsWith('<') || raw.startsWith('`')) {
      token = { type: 'literal', text: raw };
    } else if (label != null) {
      const destination = linkDestination(target);
      const href = !raw.startsWith('!') && label.trim() && destination && safeHref(destination.url);
      token = href ? { type:'link',text:label,href,...(destination.title!==undefined?{title:destination.title}:{}) }
        : { type:'literal',text:raw };
      if (href && visualRanges) {
        const labelStart = start + 1, labelEnd = labelStart + label.length;
        visualRanges.push({from:labelStart,to:labelEnd,style:'link'},
          {from:start,to:labelStart,hide:true},{from:labelEnd,to:pattern.lastIndex,hide:true});
        const nested=[];
        inlineTokens(label,nested);
        visualRanges.push(...nested.map(range=>({...range,from:range.from+labelStart,to:range.to+labelStart})));
      }
    } else if (STYLES[raw]) {
      const after = text[pattern.lastIndex] || '';
      if (before === raw[0] || after === raw[0]) continue;
      const parent = open.at(-2);
      const adjacentClose = parent && text.startsWith(parent.marker,pattern.lastIndex);
      if (previous?.marker === raw && /\S/.test(before) && (!WORD.test(after) || adjacentClose)) {
        if (start > last) tokens.push(text.slice(last, start));
        const children = tokens.splice(previous.index + 1);
        tokens[previous.index] = { type: STYLES[raw], children };
        visualRanges?.push({from:previous.end,to:start,style:STYLES[raw]},
          {from:previous.start,to:previous.end,hide:true},{from:start,to:pattern.lastIndex,hide:true});
        open.pop();
        last = pattern.lastIndex;
        continue;
      }
      const adjacentOpen = previous?.end === start;
      if (before === '@' || (WORD.test(before) && !adjacentOpen) || !/\S/.test(after) || open.some(item=>item.marker===raw)) continue;
      token = raw;
    } else {
      if (raw.startsWith('@') || raw.startsWith(':') || /[\p{L}\p{N}@/]/u.test(before)) continue;
      token = bareLink(raw, open);
      if (!token) continue;
      pattern.lastIndex = start + token.text.length;
      visualRanges?.push({from:start,to:pattern.lastIndex,style:'link'});
    }
    if (start > last) tokens.push(text.slice(last, start));
    if (typeof token === 'string') open.push({ marker: raw, index: tokens.length, start, end:pattern.lastIndex });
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

// Presentation-only spans for the optional visual composer. The original
// Markdown document remains the sole editable/saved value. Reuse the message
// parser's successful token decisions rather than introducing a second dialect.
export function visualMarkdownRanges(source) {
  // Rendering decorations is optional for exceptionally large unsent drafts.
  if(source.length>65536) return [];
  const ranges=[];
  function textRanges(text,offset) {
    for(const line of text.split('\n')) {
      const row=[];
      const item=/^(?:[-+*]|(\d{1,9})[.)])[ \t]+(\S.*)$/.exec(line);
      const prefix=item?line.length-item[2].length:0;
      if(prefix) row.push({from:0,to:prefix,style:'listMarker'});
      const inline=[];
      inlineTokens(line.slice(prefix),inline);
      row.push(...inline.map(range=>({...range,from:range.from+prefix,to:range.to+prefix})));
      ranges.push(...row.map(range=>({...range,from:range.from+offset,to:range.to+offset})));
      offset+=line.length+1;
    }
  }
  let offset=0;
  // Code fences stay visible (including incomplete ones), so there is always
  // a direct, discoverable way to edit their language or remove a fence.
  for(const match of source.matchAll(/```(?:(\w*)\r?\n)?([\s\S]*?)(?:```|$)/g)) {
    textRanges(source.slice(offset,match.index),offset);
    const start=match.index, end=start+match[0].length;
    ranges.push({from:start,to:end,style:'block'});
    offset=end;
  }
  textRanges(source.slice(offset),offset);
  return ranges.filter(range=>range.to>range.from);
}
