import { tr } from '../i18n';
import { api } from './api';
import useAppStore from '../store/useAppStore';

export async function searchUsers(q, signal = undefined) {
  return api(`/users/search?q=${encodeURIComponent(q)}`, "GET", null, true, signal);
}

export async function getContacts() {
  return api('/contacts');
}

export async function getBlockedUsers(signal) {
  return api('/contacts/blocked', 'GET', null, true, signal);
}

export async function setUserBlocked(userId, blocked) {
  const { sessionVersion } = useAppStore.getState();
  await api(`/contacts/${userId}/${blocked ? 'block' : 'unblock'}`, 'POST');
  const state = useAppStore.getState();
  if (state.sessionVersion !== sessionVersion) return;
  const update = chat => chat?.type === 'direct' && chat.other_user_id === userId
    ? { ...chat, contact_status: blocked ? 'blocked' : 'accepted' }
    : chat;
  useAppStore.setState({
    chats: state.chats.map(update),
    currentChat: update(state.currentChat),
    contactRevision: state.contactRevision + 1,
  });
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
