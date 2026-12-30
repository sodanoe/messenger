import {useEffect,useRef,useState} from 'react';
import {tr,useLanguage} from '../../i18n';
import {api} from '../../services/api';
import useAppStore from '../../store/useAppStore';
import {enrollPush,pushCanEnroll,pushSupported} from '../../utils/pushEnrollment';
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
  const pending=useRef(false),mounted=useRef(false);
  const current=()=>mounted.current&&useAppStore.getState().sessionVersion===session&&useAppStore.getState().me?.id===me?.id;
  useEffect(()=>{
    mounted.current=true;
    api('/push/subscriptions').then(value=>{if(current())setStatus(value);}).catch(()=>{});
    return()=>{mounted.current=false;};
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
    }catch{if(current())setError(tr('Не удалось изменить фоновые уведомления.'));}
    finally{pending.current=false;if(current())setBusy(false);}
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
      {pushCanEnroll(status)?<button type="button" className={styles.permissionBtn} disabled={busy} onClick={enable}>{tr('Подключить устройство')}</button>:
        <span className={styles.permissionState}>{tr(!pushSupported()?'Недоступны':'Не настроены')}</span>}
    </div>
    <div className={styles.fieldHint}>{tr(status.delivery_available?'Только общий сигнал о новом сообщении, без текста и имени отправителя.':'Доставка в закрытое приложение пока не настроена.')}</div>
    {status.subscriptions?.map(record=><div key={record.id} className={styles.settingField}>
      <span className={styles.fieldHint}>{tr('Подписка до {}',fmtDateTime(record.expires_at))}</span>
      <button type="button" className={styles.permissionBtn} disabled={busy} onClick={()=>revoke(record)}>{tr('Отключить')}</button>
    </div>)}
    {error&&<div role="alert" className={styles.fieldHint}>{error}</div>}
  </>;
}
