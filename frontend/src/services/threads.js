import { api } from './api';

function pageQuery(cursor) {
  const params = new URLSearchParams({ limit: '50' });
  if (cursor != null) params.set('cursor', String(cursor));
  return params;
}

export function listThreads(chatId, cursor = null, signal = undefined) {
  return api(`/chats/${chatId}/threads/?${pageQuery(cursor)}`, 'GET', null, true, signal);
}

export function getThread(chatId, rootId, cursor = null, signal = undefined) {
  return api(`/chats/${chatId}/threads/${rootId}/messages?${pageQuery(cursor)}`, 'GET', null, true, signal);
}
