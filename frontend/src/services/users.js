import { api } from './api';

export async function listUsers(query = '', cursor = null, signal = undefined) {
  const params = new URLSearchParams({ q: query });
  if (cursor != null) params.set('cursor', cursor);
  return api('/users/directory?' + params, 'GET', null, true, signal);
}
