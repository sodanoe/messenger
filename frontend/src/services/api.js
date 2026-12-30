import { tr } from '../i18n';
import { API_BASE } from '../config';
import useAppStore, { sameSession } from '../store/useAppStore';
import { mediaFingerprint } from './mediaFingerprint';
import { captureLocalVideo, posterPath } from '../utils/videoPoster';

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
    cache: 'no-store',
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
    cache: 'no-store',
    headers: token ? { Authorization: "Bearer " + token } : {},
    signal: AbortSignal.timeout(10000),
  }).finally(() => { pendingLogout = null; });
  const response = await pendingLogout;
  if (!response.ok) throw new Error(tr("Не удалось завершить сессию на сервере"));
}

// Public credential exchange deliberately cannot use a bearer from another
// tab/account. Return the HTTP status with the JSON, even when the local
// session moved: the caller must revoke an exact late result, not lose it.
const publicCredentialPaths = new Set(['/auth/login','/auth/register','/auth/login/totp',
  '/auth/login/totp/cancel','/auth/totp/recovery/confirm','/auth/totp/recovery/cancel']);
export async function credentialExchange(path,body,signal) {
  if(!publicCredentialPaths.has(path))throw new Error('Unsupported credential exchange');
  if(pendingLogout&&(path==='/auth/login'||path==='/auth/register'))await pendingLogout.catch(()=>{});
  const response=await fetch(API_BASE()+path,{
    method:'POST',signal,cache:'no-store',
    credentials:['/auth/login','/auth/register','/auth/login/totp'].includes(path)?'include':'omit',
    headers:{'Content-Type':'application/json'},body:JSON.stringify(body),
  });
  const data=response.status===204?null:await response.json().catch(()=>null);
  if(!response.ok){
    const detail=typeof data?.detail==='string'?data.detail:`HTTP ${response.status}`;
    throw Object.assign(new Error(detail),{status:response.status,code:data?.error?.code});
  }
  return {status:response.status,data};
}

// Revoke only the late bearer, never the current browser's refresh cookie.
// Omit credentials so Set-Cookie on logout cannot erase another tab's session.
export async function revokeLateBearer(token) {
  return fetch(API_BASE()+'/auth/logout',{
    method:'POST',credentials:'omit',cache:'no-store',
    headers:{Authorization:'Bearer '+token},signal:AbortSignal.timeout(10000),
  });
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
    if (r.status === 400 && msg === 'GIF animation is too large: maximum 500 frames and 50 million total decoded pixels. Reduce dimensions or frames.') {
      code = 'GIF_ANIMATION_LIMIT';
      msg = tr('GIF слишком большой: максимум 500 кадров и 50 млн пикселей во всех кадрах. Уменьшите размер или число кадров.');
    }
    if (r.status === 429 && ['Message write rate limit exceeded','Group mention sender limit exceeded','Group mention chat limit exceeded'].includes(msg)) {
      const remaining = Number(r.headers.get('Retry-After'));
      msg = Number.isFinite(remaining) && remaining > 0
        ? tr('Слишком много действий с сообщениями. Повторите через {} с.',remaining)
        : tr('Слишком много действий с сообщениями. Повторите позже.');
    }
    throw Object.assign(new Error(msg), { status: r.status, code });
  }

  if (r.status === 204) return null;
  const data = path.startsWith('/media/') && path !== '/media/policy' && method === 'GET'
    ? await r.blob() : await r.json();
  checkSession(sessionVersion);
  return data;
}

/** The password endpoint is bearer-authenticated and revokes every old
 * refresh/session server-side. Do not send/accept cookies here: a delayed
 * Set-Cookie deletion must not erase a newer account's refresh cookie.
 * A credential mutation is never refreshed/retried automatically.
 */
export async function changeOwnPassword(body) {
  const {sessionVersion}=useAppStore.getState();
  checkSession(sessionVersion);
  const {token}=useAppStore.getState();
  if(!token)throw new Error(tr('Сессия изменилась'));
  const response=await fetch(API_BASE()+'/auth/change-password',{
    method:'POST',credentials:'omit',cache:'no-store',
    headers:{'Content-Type':'application/json',Authorization:'Bearer '+token},
    body:JSON.stringify(body),signal:AbortSignal.timeout(20000),
  });
  checkSession(sessionVersion);
  if(response.status===204)return;
  if(response.ok)throw new Error(tr('Некорректный ответ сервера'));
  let message='HTTP '+response.status;
  try {
    const data=await response.json();
    message=Array.isArray(data.detail)?data.detail.map(item=>item.msg).join(', '):
      data.detail||data.error?.message||message;
  }catch{/* Non-JSON errors still carry their status. */}
  checkSession(sessionVersion);
  throw Object.assign(new Error(message),{status:response.status});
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

// The UI checks the current shared limit before sending any bytes. The
// server independently enforces it, even if the setting changes in flight.
function validateUploadPolicy(file, policy) {
  if (!Number.isSafeInteger(policy.max_upload_bytes) || policy.max_upload_bytes < 1 ||
      policy.max_upload_bytes !== policy.max_upload_mb * 1024**2) {
    throw new Error(tr("Не удалось получить лимит загрузки"));
  }
  if (file.size > policy.max_upload_bytes) {
    throw new Error(tr("Файл слишком большой (макс {} MiB)",policy.max_upload_mb));
  }
  return policy;
}

export async function checkUploadPolicy(file) {
  return validateUploadPolicy(file, await api('/media/policy'));
}

export function uploadMedia(file, knownPolicy = null, isCurrent = () => true) {
  const {sessionVersion} = useAppStore.getState();
  const guard = () => {
    checkSession(sessionVersion);
    if (!isCurrent()) throw new Error(tr("Загрузка отменена"));
  };
  const upload = async () => {
    guard();
    const image = isImageUpload(file);
    const posterTask = image ? Promise.resolve(null) : captureLocalVideo(file).catch(()=>null);
    const finish = async media => {
      // Failure to obtain/store a poster never invalidates the video upload.
      const path=posterPath({url:media?.url,name:file.name,size:media?.size});
      if(path){
        try {
          const poster=await posterTask;
          guard();
          if(poster){
            const body=new FormData();
            body.append('file',poster,'poster.jpg');
            await api(path,'POST',body,true,AbortSignal.timeout(6000));
          }
        } catch { /* Optional, older servers and unsupported codecs safely fall back. */ }
      }
      guard();
      return media;
    };
    const hint = await mediaFingerprint(file, image);
    guard();
    if (hint !== null) {
      let result;
      try {
        result = await api('/media/reuse', 'POST', hint);
      } catch (error) {
        // Old API deployments can explicitly lack the endpoint. Do not retry
        // network/authorization/quota errors as multipart: the POST outcome
        // may be uncertain, or the same quota would be violated.
        if (![404,405,501].includes(error.status)) throw error;
        result = {media:null};
      }
      guard();
      if (result?.media) return finish(result.media);
      if (result?.media !== null) throw new Error(tr("Некорректный ответ сервера"));
    }
    guard();
    return finish(await uploadFile(image ? '/media/upload' : '/media/files', file));
  };
  if (knownPolicy !== null) {
    validateUploadPolicy(file, knownPolicy);
    return upload();
  }
  return checkUploadPolicy(file).then(upload);
}

export async function uploadAvatar(file) {
  const {sessionVersion} = useAppStore.getState();
  await checkUploadPolicy(file);
  checkSession(sessionVersion);
  return uploadFile('/users/me/avatar', file);
}
