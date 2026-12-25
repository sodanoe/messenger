import { tr } from '../i18n';
import { api } from './api';

export async function searchUsers(q, signal = undefined) {
  return api(`/users/search?q=${encodeURIComponent(q)}`, "GET", null, true, signal);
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
