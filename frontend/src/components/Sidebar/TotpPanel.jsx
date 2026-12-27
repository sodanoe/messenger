import { useEffect, useRef, useState } from 'react';
import { tr } from '../../i18n';
import { factorReady, totpExchange, totpStatus, totpError } from '../../services/totp';
import { FactorField, PendingCodes } from '../TotpFields';
import useAppStore from '../../store/useAppStore';
import toast from 'react-hot-toast';
import styles from './Sidebar.module.css';

const titles={enable:'Включить 2FA',replace:'Заменить аутентификатор',rotate:'Обновить резервные коды 2FA',disable:'Отключить 2FA'};
export default function TotpPanel() {
  const [status,setStatus]=useState(null);
  const [purpose,setPurpose]=useState('');
  const [pending,setPending]=useState(null);
  const [password,setPassword]=useState('');
  const [method,setMethod]=useState('totp');
  const [code,setCode]=useState('');
  const [ack,setAck]=useState(false);
  const [busy,setBusy]=useState(false);
  const [uncertain,setUncertain]=useState(false);
  const [error,setError]=useState('');
  const [retry,setRetry]=useState(0);
  const request=useRef(null);
  const deadline=useRef(0);
  const proof=useRef(null);
  const [remaining,setRemaining]=useState(0);
  const active=useRef(true);
  useEffect(()=>{active.current=true;return()=>{active.current=false;request.current?.abort();};},[]);
  useEffect(()=>{
    const refresh=()=>setRetry(v=>v+1);
    window.addEventListener('focus',refresh);
    window.addEventListener('msng:totp-security-updated',refresh);
    return()=>{window.removeEventListener('focus',refresh);window.removeEventListener('msng:totp-security-updated',refresh);};
  },[]);
  useEffect(()=>{
    if(!pending)return;
    const timer=setInterval(()=>{
      const left=Math.max(0,Math.ceil((deadline.current-Date.now())/1000));
      setRemaining(left);
      if(!left){setPending(null);setCode('');setAck(false);setUncertain(true);setError(tr('Время подтверждения истекло. Начните заново.'));}
    },1000);
    return()=>clearInterval(timer);
  },[pending]);
  useEffect(()=>{
    const c=new AbortController();
    totpStatus(c.signal).then(result=>{if(!c.signal.aborted)setStatus(result);})
      .catch(e=>{if(!c.signal.aborted)setError(tr(totpError(e)));});
    return()=>c.abort();
  },[retry]);
  function reset(){
    proof.current=null;setUncertain(false);setPurpose('');setPending(null);setPassword('');setCode('');setAck(false);setMethod('totp');setError('');
    setRetry(v=>v+1);
  }
  async function cancel(){
    if(request.current)return;
    if(!proof.current){reset();return;}
    const c=new AbortController();request.current=c;setBusy(true);setError('');
    try {
      await totpExchange('/auth/totp/cancel',{setup_ticket:proof.current},AbortSignal.any([c.signal,AbortSignal.timeout(10000)]));
      if(active.current&&!c.signal.aborted)reset();
    }catch(e){
      if(active.current&&!c.signal.aborted){setUncertain(true);setPending(null);setPassword('');setCode('');setAck(false);setError(tr(totpError(e)));}
    }finally{
      if(request.current===c){request.current=null;if(active.current)setBusy(false);}
    }
  }
  function choose(value){setPurpose(value);setPassword('');setCode('');setAck(false);setError('');}
  async function submit(e){
    e.preventDefault();
    if(request.current||uncertain)return;
    const c=new AbortController();request.current=c;setBusy(true);setError('');
    const current=()=>active.current&&request.current===c&&!c.signal.aborted;
    const signal=AbortSignal.any([c.signal,AbortSignal.timeout(20000)]);
    const done=()=>{toast.success(tr('Настройки 2FA изменены. Войдите заново.'));useAppStore.getState().logout();};
    try {
      if(pending){
        if(!ack||(pending.seed&&!factorReady('totp',code)))return;
        if(Date.now()>=deadline.current){reset();return;}
        const submitted=code;setCode('');
        await totpExchange('/auth/totp/confirm',{setup_ticket:pending.setup_ticket,acknowledged:true,...(pending.seed?{code:submitted}:{})},signal);
        if(current())done();
      }else{
        if(!password || (status.enabled&&!factorReady(method,code)))return;
        const body={password,...(status.enabled?{method,code}:{})};
        setPassword('');setCode('');
        if(purpose==='disable'){
          if(!ack)return;
          await totpExchange('/auth/totp/disable',body,signal);
          if(current())done();
        }else{
          const r=await totpExchange('/auth/totp/setup',{...body,purpose},signal);
          if(current()){setPending(r);proof.current=r.setup_ticket;deadline.current=Date.now()+r.expires_in*1000;setRemaining(r.expires_in);setAck(false);setMethod('totp');}
        }
      }
    }catch(e){if(current()){setError(tr(totpError(e)));if(!e.status||e.status>=500||e.status===401){setUncertain(true);setPending(null);setPassword('');setCode('');setAck(false);}}}
    finally{if(request.current===c){request.current=null;if(active.current)setBusy(false);}}
  }
  const enabled=Boolean(status?.enabled);
  const ready=pending?ack&&(!pending.seed||factorReady('totp',code)):password&&(!enabled||factorReady(method,code))&&(purpose!=='disable'||ack);
  return <section className={`${styles.personalRecovery} ${styles.securitySection}`} data-security-part="totp" aria-label={tr('Двухфакторная аутентификация')} aria-busy={!status&&!error}>
    <h3 className={styles.securitySectionTitle}>{tr('Двухфакторная аутентификация')}</h3>
    {status&&<p>{tr(enabled?'2FA включена':'2FA выключена')}</p>}
    {enabled&&<small>{tr('Осталось резервных кодов 2FA: {}',status.backup_count)}. {tr('Последний резервный код 2FA предназначен только для восстановления при входе.')}</small>}
    {error&&<p role="alert">{error}</p>}
    {!status&&<button type="button" className={styles.permissionBtn} onClick={reset}>{tr('Обновить')}</button>}
    {status&&!purpose&&<>
      {!enabled&&status.enrollment_available&&<button type="button" className={styles.saveBtn} onClick={()=>choose('enable')}>{tr(titles.enable)}</button>}
      {!enabled&&!status.enrollment_available&&<small>{tr('Администратор сервера пока не разрешил подключение 2FA.')}</small>}
      {enabled&&['replace','rotate','disable'].map(value=><button type="button" key={value} className={styles.permissionBtn} onClick={()=>choose(value)}>{tr(titles[value])}</button>)}
    </>}
    {status&&purpose&&<form className={styles.personalRecovery} onSubmit={submit}>
      <strong>{tr(titles[purpose])}</strong>
      {uncertain?null:pending?<><p>{tr('Осталось времени: {} с.',remaining)}</p><PendingCodes pending={pending} ack={ack} setAck={setAck} busy={busy}/>
        {pending.seed&&<FactorField method="totp" code={code} setCode={setCode} busy={busy} onlyTotp autoFocus/>}</>:<>
        <label>{tr('Текущий пароль')}<input className={styles.fieldInput} type="password" autoComplete="current-password" value={password} onChange={e=>setPassword(e.target.value)} disabled={busy}/></label>
        {enabled&&<FactorField method={method} code={code} setMethod={v=>{setMethod(v);setCode('');}} setCode={setCode} busy={busy}/>}
        {purpose==='disable'&&<label><input type="checkbox" checked={ack} disabled={busy} onChange={e=>setAck(e.target.checked)}/>{tr('Я осознанно отключаю двухфакторную защиту')}</label>}
      </>}
      <p className={styles.fieldHint}>{tr('После подтверждения все сеансы завершатся. Потребуется новый вход.')}</p>
      <button type="submit" className={styles.saveBtn} disabled={uncertain||!ready||busy}>{tr(pending||purpose==='disable'?'Подтвердить действие':'Продолжить')}</button>
      <button type="button" className={styles.permissionBtn} disabled={busy} onClick={cancel}>{tr('Отмена')}</button>
      {uncertain&&<button type="button" disabled={busy} className={styles.permissionBtn} onClick={reset}>{tr('Очистить форму и проверить статус')}</button>}
    </form>}
  </section>;
}
