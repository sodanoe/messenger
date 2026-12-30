import {useEffect,useRef,useState} from 'react';
import {tr,useLanguage} from '../../i18n';
import {api} from '../../services/api';
import useAppStore from '../../store/useAppStore';
import {enrollPush,pushCanEnroll,pushSupported,pushPermission} from '../../utils/pushEnrollment';
import {fmtDateTime} from '../../utils/format';
import styles from './Sidebar.module.css';

function localKey(id){return 'msng_push_subscription:'+id;}
function getLocal(id){try{return localStorage.getItem(localKey(id));}catch{return null;}}
function setLocal(id,value){try{if(value)localStorage.setItem(localKey(id),value);else localStorage.removeItem(localKey(id));}catch{/* optional */}}

export default function BackgroundPushSettings(){
  useLanguage();
  const me=useAppStore(state=>state.me);
  const session=useAppStore(state=>state.sessionVersion);
  const [status,setStatus]=useState(null),[busy,setBusy]=useState(false),[error,setError]=useState('');
  const [permission,setPermission]=useState(pushPermission);
  const pending=useRef(false),mounted=useRef(false);
  const current=()=>mounted.current&&useAppStore.getState().sessionVersion===session&&useAppStore.getState().me?.id===me?.id;
  useEffect(()=>{
    mounted.current=true;
    api('/push/subscriptions').then(value=>{if(current())setStatus(value);}).catch(()=>{});
    const refresh=()=>{if(current()){setPermission(pushPermission());setError(value=>value==='permission_denied'&&pushPermission()!=='denied'?'':value);}};
    window.addEventListener('focus',refresh);
    document.addEventListener('visibilitychange',refresh);
    return()=>{mounted.current=false;window.removeEventListener('focus',refresh);document.removeEventListener('visibilitychange',refresh);};
    // ProfilePanel keys this component by session+account.
    // eslint-disable-next-line react-hooks/exhaustive-deps
  },[session,me?.id]);
  async function perform(action){
    if(pending.current||!current())return;
    pending.current=true;setBusy(true);setError('');
    try{
      await action();
      if(current()){
        const next=await api('/push/subscriptions');
        if(current())setStatus(next);
      }
    }catch(err){if(current())setError(err?.code||'unknown');}
    finally{pending.current=false;if(current()){setBusy(false);setPermission(pushPermission());}}
  }
  async function enable(){
    await perform(async()=>{
      const record=await enrollPush({status,isCurrent:current,save:data=>api('/push/subscriptions','POST',data)});
      if(record&&current())setLocal(me.id,record.id);
    });
  }
  async function revoke(record){
    await perform(async()=>{
      await api('/push/subscriptions/'+record.id,'DELETE');
      if(!current()||getLocal(me.id)!==record.id)return;
      setLocal(me.id,null);
      try{
        const registration=await navigator.serviceWorker?.getRegistration('/sw.js');
        if(!current())return;
        const subscription=await registration?.pushManager?.getSubscription();
        if(current())await subscription?.unsubscribe();
      }catch{/* server revoke remains authoritative */}
    });
  }
  if(!status)return null; // older server or unavailable capability
  return <>
    <div className={styles.settingField}>
      <span className={styles.settingLabel}>{tr('Фоновые уведомления')}</span>
      {pushCanEnroll(status)&&permission!=='denied'?<button type="button" className={styles.permissionBtn} disabled={busy} onClick={enable}>{tr('Подключить устройство')}</button>:
        <span className={styles.permissionState}>{tr(!pushSupported()?'Недоступны':pushCanEnroll(status)&&permission==='denied'?'Запрещены браузером':'Не настроены')}</span>}
    </div>
    <div className={styles.fieldHint}>{tr(status.delivery_available?'Только общий сигнал о новом сообщении, без текста и имени отправителя.':'Доставка в закрытое приложение пока не настроена.')}</div>
    {pushCanEnroll(status)&&permission==='denied'&&<div className={styles.fieldHint}>{tr('Разрешение можно изменить в настройках сайта в браузере.')}</div>}
    {status.subscriptions?.map((record,index)=>{
      const name=getLocal(me.id)===record.id?tr('Это устройство'):tr('Устройство {}',index+1);
      const expiry=tr('Подписка до {}',fmtDateTime(record.expires_at));
      return <div key={record.id} className={styles.settingField}>
        <span className={styles.fieldHint}>{name} · {expiry}</span>
        <button type="button" className={styles.permissionBtn} disabled={busy}
          aria-label={`${tr('Отключить')} — ${name} · ${expiry}`} onClick={()=>revoke(record)}>{tr('Отключить')}</button>
      </div>;
    })}
    {error&&<div role="alert" className={styles.fieldHint}>{tr({
      permission_denied:'Разрешение на уведомления запрещено браузером.',
      permission_cancelled:'Разрешение не предоставлено. Можно попробовать снова.',
      worker_timeout:'Не удалось запустить фоновый обработчик. Попробуйте позже.',
    }[error]||'Не удалось изменить фоновые уведомления.')}</div>}
  </>;
}
