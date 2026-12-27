import { api } from './api';

export function mentionSuggestions(chatId, q, signal, includeGroups = false) {
  const params = new URLSearchParams({ q, limit: '20' });
  if (includeGroups) params.set('include_groups', 'true');
  return api(`/chats/${chatId}/mentionable?${params}`, 'GET', null, true, signal);
}

export function listMentions(cursor = null, signal = undefined) {
  const params = new URLSearchParams({ limit: '50' });
  if (cursor != null) params.set('cursor', String(cursor));
  return api(`/mentions/?${params}`, 'GET', null, true, signal);
}

// A suggestion is only triggered by a mention token, not a pasted email.
export function findMentionQuery(value, caret) {
  const before = value.slice(0, caret);
  const match = /(?<![\p{L}\p{N}_.+\-/@\\#%=?!&])@(?:\{([^{}\r\n]{0,64})|([\p{L}\p{N}_.-]{0,64}))$/u.exec(before);
  if (!match) return null;
  const prefix = before.slice(0,match.index);
  if (/(?:\b[a-z][a-z0-9+.-]*:\/\/|www\.|mailto:|\/\/)[^\s<]*$/i.test(prefix) || /(?:^|\n)(?: {4}|\t)[^\n]*$/.test(prefix)) return null;
  const outsideFences = prefix.replace(/```[\s\S]*?```|~~~[\s\S]*?~~~/g,'');
  if (/```|~~~/.test(outsideFences) || /`[^`\n]*$/.test(outsideFences.replace(/`[^`\n]*`/g,''))) return null;
  return { start: match.index, end: caret, query: match[1] ?? match[2] ?? '', braced: match[1] !== undefined };
}

// Rich text marks already define excluded runs; literal stars/backticks are text.
export function findRichMentionQuery(value,caret){
  const before=value.slice(0,caret);
  const match=/(?<![\p{L}\p{N}_.+\-/@\\#%=?!&])@(?:\{([^{}\r\n]{0,64})|([\p{L}\p{N}_.-]{0,64}))$/u.exec(before);
  if(!match)return null;
  const prefix=before.slice(0,match.index);
  if(/(?:\b[a-z][a-z0-9+.-]*:\/\/|www\.|mailto:|\/\/)[^\s<]*$/i.test(prefix))return null;
  return {start:match.index,end:caret,query:match[1]??match[2]??'',braced:match[1]!==undefined};
}
export function displayMentions(message) {
  return message.group_mention ? [...(message.mentions || []), { username: message.group_mention }] : message.mentions;
}

export function insertMention(value, match, token) {
  const tail = value.slice(match.end);
  const separator = /^\s/.test(tail) ? '' : ' ';
  const next = value.slice(0, match.start) + token + separator + tail;
  return { value: next, caret: match.start + token.length + (separator || tail.startsWith(' ') ? 1 : 0) };
}
