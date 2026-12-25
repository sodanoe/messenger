import { api } from './api';

export async function createGroup(name, memberIds = []) {
  return api('/chats/group', 'POST', { name, member_ids: memberIds });
}

export async function setGroupArchived(groupId, archived) {
  return api('/chats/' + groupId + '/archive', 'PATCH', { archived });
}

export async function renameGroup(groupId, name) {
  return api(`/chats/${groupId}/name`, "PATCH", { name: name.trim() });
}

export async function deleteGroup(groupId) {
  return api(`/chats/${groupId}`, 'DELETE');
}

export async function getGroupMembers(groupId, signal = undefined) {
  return api(`/chats/${groupId}/members`, "GET", null, true, signal);
}

export async function inviteMember(groupId, userId) {
  return api(`/chats/${groupId}/members`, 'POST', { user_id: userId });
}

export async function removeMember(groupId, userId) {
  return api(`/chats/${groupId}/members/${userId}`, 'DELETE');
}

export async function setGroupMemberRole(groupId, userId, role) {
  return api(`/chats/${groupId}/members/${userId}/role`, "PATCH", { role });
}

export async function leaveGroup(groupId, myUserId) {
  return api(`/chats/${groupId}/members/${myUserId}`, 'DELETE');
}
