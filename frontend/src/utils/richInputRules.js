import { linkDestination } from './messageMarkup.js';
import { safeRichHref } from './richContent.js';

// Shortcuts, not a document parser. Offsets are UTF-16 (PM positions).
export const MAX_INPUT_LINE = 4096;
const styles = {'**':'bold', '__':'bold', '*':'italic', '_':'italic', '~~':'strike'};
const boundary = /[\s([{"'«“*_~>—]/u;

export function blockShortcut(line) {
  const list = /^(?:[-+*]|([1-9]\d{0,8})[.)]) $/.exec(line);
  if (list) return list[1] ? {type:'ordered_list', attrs:{start:Number(list[1])}} : {type:'bullet_list'};
  const fence = /^```([a-z0-9_+-]{0,32}) $/i.exec(line);
  return fence ? {type:'code_block', attrs:{language:fence[1].toLowerCase() || null}} : null;
}

// Return only the pair closed by the last character. Never reinterpret an
// earlier pair (including one restored by Undo). Keep escape slashes literal.
export function inlineShortcut(line) {
  if (line.length > MAX_INPUT_LINE || /[\r\n]/.test(line)) return null;
  const stack = [];
  let code = -1, label = -1, target = -1, depth = 0;
  for (const match of line.matchAll(/\\[\s\S]|`+|\*+|_+|~+|\[|\]\(?|[()]/g)) {
    const [token] = match, at = match.index, end = at + token.length;
    if (depth) {
      if (token === '(' || token === '](') depth++;
      if (token === ')' && --depth === 0) {
        if (end === line.length && line[label-1] !== '!' && line.slice(label+1,target).trim()) {
          const dest = linkDestination(line.slice(target+2,at));
          const href = dest && safeRichHref(dest.url);
          if (href) return {type:'link', start:label, from:label+1, to:target,
            attrs:{href, title:dest.title ?? null}};
        }
        label = -1;
      }
      continue;
    }
    if (token[0] === '`') {
      if (token !== '`') return null;
      if (code < 0) code = at;
      else {
        if (end === line.length && at > code+1) return {type:'code', start:code, from:code+1, to:at};
        code = -1;
      }
      continue;
    }
    if (code >= 0) continue;
    if (token === '[') label = line[at-1] === '[' ? -1 : at;
    if (token === ']') label = -1;
    if (token === '](' && label >= 0) { target = at; depth = 1; }
    if (!styles[token]) continue;
    const previous = stack.at(-1);
    if (previous?.token === token) {
      // A single star after a space might be the start of **bold**.
      if (token.length === 1 && /\s/.test(line[at-1])) continue;
      stack.pop();
      if (end === line.length && line.slice(previous.from,at).trim()) {
        return {type:styles[token], start:previous.start, from:previous.from, to:at};
      }
    } else if ((!at || boundary.test(line[at-1])) && line[at-1] !== token[0] &&
               (token.length > 1 || !/\s/.test(line[end]))) {
      stack.push({token, start:at, from:end});
    }
  }
  return null;
}
