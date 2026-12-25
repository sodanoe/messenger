import { api } from './api';

export function mentionSuggestions(chatId, q, signal) {
  const params = new URLSearchParams({ q, limit: '20' });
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
  const match = /(?<![\p{L}\p{N}_.+\-/@])@(?:\{([^{}\r\n]{0,64})|([\p{L}\p{N}_.-]{0,64}))$/u.exec(before);
  return match ? { start: match.index, end: caret, query: match[1] ?? match[2] ?? '' } : null;
}

export function insertMention(value, match, token) {
  const tail = value.slice(match.end);
  const separator = /^\s/.test(tail) ? '' : ' ';
  const next = value.slice(0, match.start) + token + separator + tail;
  return { value: next, caret: match.start + token.length + (separator || tail.startsWith(' ') ? 1 : 0) };
}
