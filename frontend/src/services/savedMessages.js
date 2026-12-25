import { api } from './api';
import useAppStore from '../store/useAppStore';

const path = (chatId, messageId) => `/chats/${chatId}/messages/${messageId}/saved`;

export function listSavedMessages(cursor = null, signal = undefined) {
  const params = new URLSearchParams({limit:'50'});
  if (cursor != null) params.set('cursor', String(cursor));
  return api('/saved/?' + params, 'GET', null, true, signal);
}

export function getMessageSaved(chatId, messageId, signal) {
  return api(path(chatId, messageId), 'GET', null, true, signal);
}

export async function setMessageSaved(chatId, messageId, saved) {
  const {sessionVersion} = useAppStore.getState();
  const result = await api(path(chatId, messageId), 'PATCH', {saved});
  const state = useAppStore.getState();
  if (state.sessionVersion === sessionVersion) state.refreshSavedInbox();
  return result;
}
