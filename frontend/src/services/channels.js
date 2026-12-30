import { api } from './api';

export const validChannelSlug = slug => /^[a-z0-9][a-z0-9-]{1,62}[a-z0-9]$/.test(slug);

export function listChannels(cursor = null, signal = undefined, search = "") {
  const query = new URLSearchParams({ limit: '50' });
  if (cursor != null) query.set('cursor', String(cursor));
  if (search) query.set('q', search);
  return api(`/channels/?${query}`, 'GET', null, true, signal);
}

export function createChannel({ name, slug, visibility, description, posting_policy = "open" }) {
  return api('/channels/', 'POST', { name: name.trim(), slug: slug.trim(), visibility, ...(posting_policy === "open" ? {} : { posting_policy }), description: description.trim() });
}

export function updateChannel(id, { name, description }) {
  return api(`/channels/${id}`, "PATCH", { name: name.trim(), description: description.trim() });
}

export function joinChannel(id) {
  return api(`/channels/${id}/join`, 'POST');
}

export function leaveChannel(id) {
  return api(`/channels/${id}/membership`, 'DELETE');
}

export function transferChannelOwnership(id, userId) {
  return api(`/channels/${id}/ownership`, 'PATCH', { user_id: userId });
}

export function updateChannelPosting(id, posting_policy, author_ids) {
  return api(`/channels/${id}`, 'PATCH', { posting_policy, author_ids });
}
