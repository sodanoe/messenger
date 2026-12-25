import { api } from './api';
import useAppStore from '../store/useAppStore';

const path = (chatId,messageId) => `/chats/${chatId}/messages/${messageId}/pinned`;

export function listPinnedMessages(chatId, cursor = null, signal = undefined) {
  const params = new URLSearchParams({limit:'50'});
  if (cursor != null) params.set('cursor', String(cursor));
  return api(`/chats/${chatId}/pins?` + params, 'GET', null, true, signal);
}

export function getMessagePinned(chatId,messageId,signal) {
  return api(path(chatId,messageId),'GET',null,true,signal);
}

export async function setMessagePinned(chatId,messageId,pinned) {
  const {sessionVersion} = useAppStore.getState();
  const result = await api(path(chatId,messageId),'PATCH',{pinned});
  const state = useAppStore.getState();
  if (state.sessionVersion === sessionVersion) state.refreshPins();
  return result;
}
