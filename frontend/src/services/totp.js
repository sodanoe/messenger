import { api, credentialExchange, revokeLateBearer } from './api';
import useAppStore from '../store/useAppStore';
import { sessionIdentity } from '../store/authSlice';
import { draftStorage } from '../utils/draftStorage';

const publicPaths=new Set(['/auth/login/totp','/auth/login/totp/cancel','/auth/totp/recovery/confirm','/auth/totp/recovery/cancel']);
export const totpStatus = signal => api('/auth/totp', 'GET', null, true, signal);
export const totpExchange = (path, body, signal) => publicPaths.has(path)
  ?credentialExchange(path,body,signal):api(path,'POST',body,false,signal);
export const factorReady = (method, code) => method === 'totp' ? /^[0-9]{6}$/.test(code) : method==='backup'&&/^msng_2fa_[A-Za-z0-9_-]{22,64}$/.test(code);
const nonempty=value=>typeof value==='string'&&value.length>0;
const bearerShape=token=>nonempty(token)&&/^[A-Za-z0-9_-]+\.[A-Za-z0-9_-]+\.[A-Za-z0-9_-]+$/.test(token)&&Boolean(sessionIdentity(token));
const duration=value=>Number.isSafeInteger(value)&&value>0&&value<=600;
export function loginResult(response) {
  const {status,data}=response||{};
  if(status===202&&data?.mfa_required===true&&nonempty(data.login_ticket)&&duration(data.expires_in)
    && !Object.hasOwn(data,'access_token')&&!Object.hasOwn(data,'recovery_required'))return 'challenge';
  if(status===202&&data?.recovery_required===true&&data.purpose==='recovery'&&nonempty(data.setup_ticket)
    && duration(data.expires_in)&&nonempty(data.seed)&&Array.isArray(data.backup_codes)
    && data.backup_codes.length===10&&data.backup_codes.every(code=>factorReady('backup',code))
    && !Object.hasOwn(data,'access_token')&&!Object.hasOwn(data,'mfa_required'))return 'recovery';
  if(status===200&&data?.token_type==='bearer'&&bearerShape(data.access_token)
    &&!Object.hasOwn(data,'mfa_required')&&!Object.hasOwn(data,'recovery_required')
    &&!Object.hasOwn(data,'login_ticket')&&!Object.hasOwn(data,'setup_ticket'))return 'session';
  return 'invalid';
}
export const stepUpBody = (enabled, method, code) => enabled ? {mfa_method:method,mfa_code:code} : {};

export function captureLoginAttempt() {
  const {token,sessionVersion,authAttemptVersion}=useAppStore.getState();
  return {token,sessionVersion,authAttemptVersion,savedToken:localStorage.getItem('msng_token')};
}
export function loginAttemptCurrent(attempt) {
  const {token,sessionVersion,authAttemptVersion}=useAppStore.getState();
  // A signed-out tab may explicitly sign in while a different tab owns
  // the current stored token. Permit only the exact captured baseline; a
  // later token change or generation event still invalidates the attempt.
  return !!attempt&&!token&&!attempt.token
    &&attempt.savedToken===localStorage.getItem('msng_token')
    &&attempt.sessionVersion===sessionVersion&&attempt.authAttemptVersion===authAttemptVersion;
}
// A short, non-queued origin-wide lock for actual credential request+commit,
// never retained while the user is typing an OTP. Browser support is optional;
// the generation/identity checks and exact cleanup remain the fallback.
export async function withCredentialCommit(attempt,run) {
  const execute=()=>{
    if(!loginAttemptCurrent(attempt))throw Object.assign(new Error('Session changed'),{status:409});
    return run();
  };
  if(typeof navigator==='undefined'||!navigator.locks?.request)return execute();
  return navigator.locks.request('messenger:credential-commit',{ifAvailable:true},lock=>{
    if(!lock)throw Object.assign(new Error('Another tab is signing in'),{status:409});
    return execute();
  });
}
export function acceptLogin(attempt,response) {
  if(!loginAttemptCurrent(attempt)||loginResult(response)!=='session')return false;
  // No await between identity check and the synchronous local session commit.
  draftStorage.purgeStored();
  useAppStore.getState().setToken(response.data.access_token);
  return true;
}
export async function cancelLoginResult(response) {
  const data=response?.data;
  try {
    if(nonempty(data?.setup_ticket)&&data?.recovery_required===true)
      await credentialExchange('/auth/totp/recovery/cancel',{setup_ticket:data.setup_ticket},AbortSignal.timeout(10000));
    if(nonempty(data?.login_ticket)&&data?.mfa_required===true)
      await credentialExchange('/auth/login/totp/cancel',{login_ticket:data.login_ticket},AbortSignal.timeout(10000));
    if(bearerShape(data?.access_token))
      await revokeLateBearer(data.access_token);
  }catch{/* Best effort, only exact proof/session; never revoke another tab. */}
}

export function totpError(error) {
  if(error?.status===429)return 'Слишком много попыток. Повторите позже.';
  if(error?.status===401 || error?.status===403 || error?.status===422 || error?.status===400)
    return 'Не удалось подтвердить 2FA. Проверьте пароль и код или начните заново.';
  if(error?.status===409)return 'Состояние 2FA изменилось. Начните заново.';
  return 'Результат 2FA не подтверждён. Проверьте состояние перед повтором.';
}
