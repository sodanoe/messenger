import { useEffect, useRef, useState } from 'react';
import { tr } from '../../i18n';
import { FactorField, PendingCodes } from '../../components/TotpFields';
import { factorReady, loginResult, totpExchange, totpError, loginAttemptCurrent, cancelLoginResult, withCredentialCommit } from '../../services/totp';
import styles from './LoginPage.module.css';

export default function TotpLogin({ticket,attempt,onSuccess,onRestart}) {
  const [recovery,setRecovery]=useState(null);
  const [method,setMethod]=useState('totp');
  const [code,setCode]=useState('');
  const [ack,setAck]=useState(false);
  const [disableAck,setDisableAck]=useState(false);
  const [busy,setBusy]=useState(false);
  const [error,setError]=useState('');
  const [uncertain,setUncertain]=useState(false);
  const request=useRef(null);
  const recoveryProof=useRef(null);
  const active=useRef(true);
  const [cancelling,setCancelling]=useState(false);
  const [deadline,setDeadline]=useState(()=>Date.now()+ticket.expires_in*1000);
  const [now,setNow]=useState(Date.now);
  useEffect(()=>{const timer=setInterval(()=>{const now=Date.now();setNow(now);if(now>=deadline){setRecovery(null);setCode('');setAck(false);setDisableAck(false);setUncertain(true);}},1000);return()=>clearInterval(timer);},[deadline]);
  const remaining=Math.max(0,Math.ceil((deadline-now)/1000));
  const showRecovery=Boolean(recovery&&remaining&&!uncertain);
  useEffect(()=>{
    active.current=true;
    return()=>{active.current=false;};
  },[]);
  useEffect(()=>{
    const invalidate=()=>{
      if(loginAttemptCurrent(attempt))return;
      request.current=null;
      cancelLoginResult({status:202,data:recoveryProof.current||{mfa_required:true,login_ticket:ticket.login_ticket}});
      onRestart(tr('Сессия изменилась'));
    };
    window.addEventListener('storage',invalidate);
    return()=>window.removeEventListener('storage',invalidate);
  },[attempt,onRestart,ticket.login_ticket]);
  const start=()=>{
    if(request.current)return null;
    const c=new AbortController();request.current=c;setBusy(true);setError('');return c;
  };
  const current=c=>active.current&&request.current===c&&!c.signal.aborted&&loginAttemptCurrent(attempt);
  const finish=c=>{if(current(c)){request.current=null;setBusy(false);}};
  async function restart(notice='') {
    if(recoveryProof.current&&request.current)return;
    // In-flight verify must be allowed to return so we can revoke a late
    // exact result. Parent ticket cancel also covers lost responses.
    request.current=null;
    const c=start();setCancelling(true);
    setCode('');setRecovery(null);setAck(false);setDisableAck(false);
    try {
      await (recoveryProof.current
        ?totpExchange('/auth/totp/recovery/cancel',{setup_ticket:recoveryProof.current.setup_ticket},AbortSignal.any([c.signal,AbortSignal.timeout(10000)]))
        :totpExchange('/auth/login/totp/cancel',{login_ticket:ticket.login_ticket},AbortSignal.any([c.signal,AbortSignal.timeout(10000)])));
    } catch {notice=tr('Не удалось подтвердить отмену. Войдите заново.');}
    if(current(c))onRestart(notice);
    finish(c);
  }
  async function verify(e) {
    e.preventDefault();
    if(uncertain||!factorReady(method,code))return;
    if(Date.now()>=deadline)return restart(tr('Время подтверждения истекло. Начните вход заново.'));
    const c=start();if(!c)return;
    const submitted=code;setCode('');
    try {
      await withCredentialCommit(attempt,async()=>{
      const r=await totpExchange('/auth/login/totp',{login_ticket:ticket.login_ticket,method,code:submitted},AbortSignal.any([c.signal,AbortSignal.timeout(20000)]));
      if(!current(c)){await cancelLoginResult(r);return;}
      if(loginResult(r)==='session')await onSuccess(r,attempt);
      else if(loginResult(r)==='recovery'){recoveryProof.current={recovery_required:true,setup_ticket:r.data.setup_ticket};setRecovery(r.data);setMethod('totp');setDeadline(Date.now()+r.data.expires_in*1000);}
      else {await cancelLoginResult(r);if(current(c))setError(tr('Неожиданный ответ сервера. Начните вход заново.'));}
      });
    } catch(e){if(current(c)){setError(tr(totpError(e)));if(!e.status||e.status>=500){setUncertain(true);setRecovery(null);setAck(false);setDisableAck(false);}}}
    finally{finish(c);}
  }
  async function recover(action) {
    if(uncertain||!recovery||(action==='replace'&&(!ack||!factorReady('totp',code)))||(action==='disable'&&!disableAck))return;
    if(Date.now()>=deadline)return restart(tr('Время подтверждения истекло. Начните вход заново.'));
    const c=start();if(!c)return;
    const submitted=code;setCode('');
    try {
      const result=await totpExchange('/auth/totp/recovery/confirm',{setup_ticket:recovery.setup_ticket,action,acknowledged:true,...(action==='replace'?{code:submitted}:{})},AbortSignal.any([c.signal,AbortSignal.timeout(20000)]));
      if(current(c)&&result.status===204)onRestart(tr('Настройки 2FA изменены. Войдите заново.'));
      else if(current(c)){setUncertain(true);setRecovery(null);setAck(false);setDisableAck(false);setError(tr(totpError({})));}
    } catch(e){if(current(c)){setError(tr(totpError(e)));if(!e.status||e.status>=500||e.status===401){setUncertain(true);setRecovery(null);setAck(false);setDisableAck(false);}}}
    finally{finish(c);}
  }
  return <form className={styles.form} onSubmit={recovery?e=>{e.preventDefault();recover('replace');}:verify}>
    <h2>{tr(recovery?'Восстановление 2FA':'Двухфакторная аутентификация')}</h2>
    <p>{tr('Осталось времени: {} с.',remaining)}</p>
    {showRecovery?<><p>{tr('Использован последний резервный код 2FA. Обычный вход недоступен, пока не восстановите или явно не отключите 2FA.')}</p>
      <PendingCodes pending={recovery} ack={ack} setAck={setAck} busy={busy}/>
      <FactorField method="totp" code={code} setCode={setCode} busy={busy} onlyTotp autoFocus key="new-factor"/>
      <button className={styles.btn} type="submit" disabled={uncertain||!remaining||busy||!ack||!factorReady('totp',code)}>{tr('Восстановить 2FA')}</button>
      <label><input type="checkbox" checked={disableAck} disabled={busy} onChange={e=>setDisableAck(e.target.checked)}/>{tr('Я осознанно отключаю двухфакторную защиту')}</label>
      <button type="button" className={styles.textButton} disabled={uncertain||!remaining||busy||!disableAck} onClick={()=>recover('disable')}>{tr('Отключить 2FA')}</button>
    </>:recovery?null:<><FactorField method={method} code={code} setMethod={v=>{setMethod(v);setCode('');}} setCode={setCode} busy={busy} autoFocus/>
      <button className={styles.btn} type="submit" disabled={uncertain||!remaining||busy||!factorReady(method,code)}>{tr('Подтвердить вход')}</button></>}
    <button type="button" className={styles.textButton} disabled={cancelling||(Boolean(recovery)&&busy)} onClick={()=>restart()}>{tr('Начать вход заново')}</button>
    {error&&<p role="alert" className={styles.error}>{error}</p>}
  </form>;
}
