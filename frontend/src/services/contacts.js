import { tr } from '../i18n';
import { api } from './api';

export async function searchUsers(q) {
  return api(`/users/search?q=${encodeURIComponent(q)}`);
}

export async function getContacts() {
  return api('/contacts');
}

export async function ensureContact(username) {
  try {
    await api('/contacts', 'POST', { username });
  } catch (error) {
    if (error.status !== 409) throw error;
    const contacts = await getContacts();
    if (!contacts.some(c => c.username === username && c.status === 'accepted')) {
      throw new Error(tr("Контакт недоступен"));
    }
  }
}

export async function getMessages(chatId, cursor = null, signal = undefined) {
  const url = cursor
    ? `/chats/${chatId}/messages?scope=timeline&cursor=${cursor}`
    : `/chats/${chatId}/messages?scope=timeline&mark_read=false`;
  return api(url, 'GET', null, true, signal);
}

export { postMessage as sendDM } from './sendMessage';

export async function deleteDM(chatId, msgId) {
  return api(`/chats/${chatId}/messages/${msgId}`, 'DELETE');
}

export async function reactDM(chatId, msgId, emoji) {
  return api(`/chats/${chatId}/messages/${msgId}/reactions`, 'POST', { emoji });
}