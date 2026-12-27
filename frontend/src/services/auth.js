import { api, credentialExchange } from './api';

export async function login(username, password, signal) {
  return credentialExchange('/auth/login', { username, password }, signal);
}

export async function register(username, password, invite_code, signal) {
  return credentialExchange('/auth/register', { username, password, invite_code }, signal);
}

export async function resetPassword(username, code, new_password) {
  return api('/auth/reset-password', 'POST', {username, code, new_password});
}

export async function fetchMe() {
  return api('/users/me');
}

export async function checkAdmin() {
  try {
    await api('/admin/media-settings');
    return true;
  } catch {
    return false;
  }
}
