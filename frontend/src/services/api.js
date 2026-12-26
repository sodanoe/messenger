import { tr } from '../i18n';
import { API_BASE } from '../config';
import useAppStore, { sameSession } from '../store/useAppStore';

const refreshes = new Map();
let pendingLogout = null;
const sessionEndpoints = new Set(['/auth/login', '/auth/register', '/auth/reset-password', '/auth/refresh', '/auth/logout']);

function checkSession(version) {
  useAppStore.getState().syncSession();
  if (useAppStore.getState().sessionVersion !== version) {
    throw new Error(tr("Сессия изменилась"));
  }
}

async function refresh(version) {
  const original = useAppStore.getState().token;
  const response = await fetch(API_BASE() + '/auth/refresh', {
    signal: AbortSignal.timeout(15000),
    method: 'POST',
    credentials: 'include',
  });
  checkSession(version);
  if (!response.ok) {
    if (response.status === 401) useAppStore.getState().logout();
    throw new Error(tr("Не удалось обновить сессию"));
  }
  const data = await response.json();
  checkSession(version);
  if (!sameSession(original, data.access_token)) {
    useAppStore.getState().logout();
    throw new Error(tr("В браузере изменилась сессия. Запрос отменён."));
  }
  useAppStore.getState().setToken(data.access_token);
}

function refreshOnce(version) {
  if (!refreshes.has(version)) {
    refreshes.set(version, refresh(version).finally(() => refreshes.delete(version)));
  }
  return refreshes.get(version);
}

export async function logoutSession() {
  checkSession(useAppStore.getState().sessionVersion);
  const { token } = useAppStore.getState();
  // Завершить локальную сессию даже при недоступном сервере.
  useAppStore.getState().logout();
  pendingLogout = fetch(API_BASE() + '/auth/logout', {
    method: 'POST',
    credentials: 'include',
    headers: token ? { Authorization: "Bearer " + token } : {},
    signal: AbortSignal.timeout(10000),
  }).finally(() => { pendingLogout = null; });
  const response = await pendingLogout;
  if (!response.ok) throw new Error(tr("Не удалось завершить сессию на сервере"));
}

export async function api(path, method = 'GET', body = null, _retry = true, signal = undefined) {
  if (pendingLogout && (path === '/auth/login' || path === '/auth/register')) {
    await pendingLogout.catch(() => {});
  }
  const { sessionVersion } = useAppStore.getState();
  checkSession(sessionVersion);
  const { token } = useAppStore.getState();
  const multipart = body instanceof FormData;
  const opts = {
    signal,
    method,
    credentials: 'include',
    headers: {
      ...(body && !multipart ? { 'Content-Type': 'application/json' } : {}),
      ...(token ? { Authorization: `Bearer ${token}` } : {}),
    },
  };
  if (body) opts.body = multipart ? body : JSON.stringify(body);

  const r = await fetch(API_BASE() + path, opts);
  checkSession(sessionVersion);
  if (r.status === 401 && _retry && token && !sessionEndpoints.has(path)) {
    if (useAppStore.getState().token === token) await refreshOnce(sessionVersion);
    checkSession(sessionVersion);
    return api(path, method, body, false, signal);
  }

  if (!r.ok) {
    let msg = `HTTP ${r.status}`;
    let code;
    try {
      const j = await r.json();
      code = j.error?.code;
      msg = Array.isArray(j.detail)
        ? j.detail.map(item => item.msg).join(', ')
        : j.detail || j.error?.message || msg;
    } catch {
      // intentional
    }
    if (r.status === 429 && msg === 'Message write rate limit exceeded') {
      const remaining = Number(r.headers.get('Retry-After'));
      msg = Number.isFinite(remaining) && remaining > 0
        ? tr('Слишком много действий с сообщениями. Повторите через {} с.',remaining)
        : tr('Слишком много действий с сообщениями. Повторите позже.');
    }
    throw Object.assign(new Error(msg), { status: r.status, code });
  }

  if (r.status === 204) return null;
  const data = path.startsWith('/media/') && method === 'GET'
    ? await r.blob() : await r.json();
  checkSession(sessionVersion);
  return data;
}

function uploadFile(path, file) {
  const body = new FormData();
  body.append('file', file);
  return api(path, 'POST', body);
}

export const IMAGE_ACCEPT = 'image/jpeg,image/png,image/gif,image/webp,.heic,.heif';
export const ATTACHMENT_ACCEPT = IMAGE_ACCEPT + ',.pdf,.txt,.md,.csv,.json,.log,.zip,.docx,.xlsx,.pptx,.odt,.ods,.odp,.7z,.gz,.mp3,.mp4,.m4a,.webm,.ogg,.wav';

export function isImageUpload(file) {
  return /^(image\/(jpeg|png|gif|webp|heic|heif))$/i.test(file.type)
    || /\.(jpe?g|png|gif|webp|heic|heif)$/i.test(file.name);
}

export function uploadMedia(file) {
  return uploadFile(isImageUpload(file) ? '/media/upload' : '/media/files', file);
}

export function uploadAvatar(file) {
  return uploadFile('/users/me/avatar', file);
}
