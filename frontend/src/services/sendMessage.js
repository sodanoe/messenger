import {mediaWire,requestMedia,sameMediaReference} from '../utils/pendingMedia';
import useAppStore from '../store/useAppStore';
import { api } from './api';

export function requestId() {
  if (crypto.randomUUID) return crypto.randomUUID();
  const data = crypto.getRandomValues(new Uint8Array(16));
  data[6] = (data[6] & 15) | 64;
  data[8] = (data[8] & 63) | 128;
  return Array.from(data, b => b.toString(16).padStart(2, '0')).join('');
}

export function newRequest(content, mediaId = null, replyId = null, prior = null, threadRootId = null) {
  if (prior && prior.content === content && sameMediaReference(requestMedia(prior),mediaId) && prior.reply_to_id === replyId && (prior.thread_root_id ?? null) === threadRootId) {
    return prior;
  }
  return { content, ...mediaWire(mediaId), reply_to_id: replyId, client_id: requestId(), ...(threadRootId != null ? {thread_root_id: threadRootId} : {}) };
}

export function postMessage(chatId, content, mediaId = null, replyId = null, key = requestId(), threadRootId = null) {
  const request = { content: content || '', ...mediaWire(mediaId), reply_to_id: replyId, client_id: key, ...(threadRootId != null ? {thread_root_id: threadRootId} : {}) };
  return postWithRetry('/chats/' + chatId + '/messages', request);
}

export function postDirectMessage(userId, content, mediaId = null, key = requestId()) {
  return postWithRetry('/chats/direct/messages', { user_id: userId, content: content || '', ...mediaWire(mediaId), client_id: key });
}

export async function postWithRetry(path, request) {
  const { sessionVersion } = useAppStore.getState();
  const send = () => api(path, 'POST', request, true, AbortSignal.timeout(30000));
  try {
    return await send();
  } catch (error) {
    const transient = error.name === 'TypeError' || error.name === 'TimeoutError' ||
      [502, 503, 504].includes(error.status);
    if (!transient) throw error;
    await new Promise(resolve => setTimeout(resolve, 450));
    const state = useAppStore.getState();
    if (!state.token || state.sessionVersion !== sessionVersion) throw error;
    return send();
  }
}
