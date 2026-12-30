import { NEW_PASSWORD_POLICY } from '../../utils/passwordPolicy';
import { useId, useLayoutEffect, useRef, useState, useSyncExternalStore } from 'react';
import { tr } from '../../i18n';
import useAppStore from '../../store/useAppStore';
import { changeOwnPassword } from '../../services/api';
import { totpError } from '../../services/totp';
import useTotpStepUp from '../../hooks/useTotpStepUp';
import { StepUpField } from '../TotpFields';
import { createProfileMutationGate } from '../../utils/profileEditing';
import { passwordChangeError } from '../../utils/passwordChange';
import toast from 'react-hot-toast';
import styles from './Sidebar.module.css';

// A submitted password change can commit even after Back. Serialize it
// across screen mounts, and never let a late response log out a newer account.
const passwordMutation=createProfileMutationGate(()=>{
  useAppStore.getState().syncSession();
  const state=useAppStore.getState();
  return {session:state.sessionVersion,userId:state.me?.id};
});
const notice={id:'password-change-result',style:{pointerEvents:'none'}};

function Eye({shown}){
  return <svg width="20" height="20" viewBox="0 0 24 24" fill="none" stroke="currentColor"
    strokeWidth="1.8" strokeLinecap="round" strokeLinejoin="round" aria-hidden="true">
    {shown?<><path d="M3 3l18 18M10.6 10.7a2 2 0 0 0 2.7 2.7"/><path d="M9.8 5a10 10 0 0 1 2.2-.3c5.5 0 9.5 7.3 9.5 7.3a17 17 0 0 1-3 3.8M6.2 6.2C3.9 8.1 2.5 12 2.5 12s4 7.3 9.5 7.3c1.4 0 2.8-.5 4-1.2"/></>:
      <><path d="M2.5 12S6.5 4.7 12 4.7s9.5 7.3 9.5 7.3-4 7.3-9.5 7.3S2.5 12 2.5 12z"/><circle cx="12" cy="12" r="3"/></>}
  </svg>;
}

function PasswordField({label,value,onChange,shown,onToggle,autocomplete,busy}){
  const id=useId();
  return <div className={styles.fieldGroup}>
    <label htmlFor={id} className={styles.fieldLabel}>{label}</label>
    <div className={styles.passwordWrap}>
      <input id={id} className={styles.fieldInput} type={shown?'text':'password'} value={value}
        autoComplete={autocomplete} autoCapitalize="none" spellCheck={false} disabled={busy}
        onChange={event=>onChange(event.target.value)} />
      <button type="button" className={styles.eyeBtn} aria-label={`${tr(shown?'Скрыть пароль':'Показать пароль')} — ${label}`}
        aria-pressed={shown} aria-controls={id} disabled={busy} onClick={onToggle}><Eye shown={shown}/></button>
    </div>
  </div>;
}

export default function PasswordChangePanel(){
  const session=useAppStore(s=>s.sessionVersion),userId=useAppStore(s=>s.me?.id);
  const identity={session,userId};
  const busy=Boolean(useSyncExternalStore(passwordMutation.subscribe,()=>passwordMutation.busy(identity)));
  const factor=useTotpStepUp();
  const [oldPassword,setOldPassword]=useState('');
  const [newPassword,setNewPassword]=useState('');
  const [confirmation,setConfirmation]=useState('');
  const [shown,setShown]=useState([false,false,false]);
  const [error,setError]=useState('');
  const mounted=useRef(false);
  useLayoutEffect(()=>{mounted.current=true;return()=>{mounted.current=false;};},[]);
  const ready=Boolean(oldPassword&&newPassword&&confirmation&&factor.ready&&!busy);

  function clear(){
    setOldPassword('');setNewPassword('');setConfirmation('');
    setShown([false,false,false]);factor.setMethod('totp');factor.clear();
  }

  async function submit(event){
    event.preventDefault();
    if(!ready)return;
    const invalid=passwordChangeError(oldPassword,newPassword,confirmation);
    if(invalid){setError(tr(invalid));return;}
    const task=passwordMutation.begin('password',identity);
    if(!task)return;
    const body={old_password:oldPassword,new_password:newPassword,...factor.body()};
    const required=factor.status===true;
    // Keep only the submitted request in memory; no credentials remain in
    // controls, visibility state, profile-level state or any draft/storage.
    clear();setError('');
    try {
      await changeOwnPassword(body);
      if(!task.isCurrent())return;
      toast.success(tr('Пароль изменён. Войдите заново'),notice);
      useAppStore.getState().logout();
    }catch(error){
      if(!task.isCurrent())return;
      const message=!error.status||error.status>=500?tr('Не удалось подтвердить смену пароля. Проверьте вход заново перед повтором.'):
        required&&[401,403,429].includes(error.status)?tr(totpError(error)):tr(error.message);
      if(mounted.current){
        setError(message);
        // An unexpected fresh-factor requirement means the displayed status
        // may be stale. Require a new verified status before another submit.
        if(error.status===403)factor.reload();
      }else toast.error(message,notice);
    }finally{task.finish();}
  }

  return <form className={`${styles.subContent} ${styles.passwordChangeForm}`} aria-label={tr('Изменить пароль')} onSubmit={submit}
    aria-busy={busy}>
    <PasswordField label={tr('Введите старый пароль')} value={oldPassword} onChange={setOldPassword}
      shown={shown[0]} onToggle={()=>setShown(v=>v.map((item,i)=>i===0?!item:item))} autocomplete="current-password" busy={busy}/>
    <PasswordField label={tr('Введите новый пароль')} value={newPassword} onChange={setNewPassword}
      shown={shown[1]} onToggle={()=>setShown(v=>v.map((item,i)=>i===1?!item:item))} autocomplete="new-password" busy={busy}/>
    <PasswordField label={tr('Повторите новый пароль')} value={confirmation} onChange={setConfirmation}
      shown={shown[2]} onToggle={()=>setShown(v=>v.map((item,i)=>i===2?!item:item))} autocomplete="new-password" busy={busy}/>
    <p className={styles.fieldHint}>{tr(NEW_PASSWORD_POLICY)}</p>
    <p className={styles.fieldHint}>{tr('После смены пароля нужно войти заново на всех устройствах.')}</p>
    <StepUpField factor={factor} busy={busy}/>
    {error&&<p role="alert" className={styles.passwordError}>{error}</p>}
    <button type="submit" className={styles.saveBtn} disabled={!ready}>{tr('Изменить пароль')}</button>
  </form>;
}
