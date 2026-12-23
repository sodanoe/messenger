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
      throw new Error('Контакт недоступен');
    }
  }
}

export async function getMessages(chatId, cursor = null) {
  const url = cursor
    ? `/chats/${chatId}/messages?cursor=${cursor}`
    : `/chats/${chatId}/messages?mark_read=false`;
  return api(url);
}

export async function sendDM(chatId, content, mediaId = null, replyToId = null) {
  return api(`/chats/${chatId}/messages`, 'POST', {
    content: content || '',
    media_id: mediaId,
    reply_to_id: replyToId,
  });
}

export async function deleteDM(chatId, msgId) {
  return api(`/chats/${chatId}/messages/${msgId}`, 'DELETE');
}

export async function reactDM(chatId, msgId, emoji) {
  return api(`/chats/${chatId}/messages/${msgId}/reactions`, 'POST', { emoji });
}