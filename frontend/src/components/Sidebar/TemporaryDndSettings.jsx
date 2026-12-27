import { useEffect, useRef, useState } from 'react';
import { tr, useLanguage } from '../../i18n';
import useAppStore from '../../store/useAppStore';
import { setTemporaryDnd } from '../../services/notificationPreferences';
import { temporaryDndActive } from '../../utils/notificationPreferences';
import { fmtDateTime } from '../../utils/format';
import styles from './Sidebar.module.css';

export default function TemporaryDndSettings() {
  useLanguage();
  const me = useAppStore(s=>s.me);
  const mounted = useRef(true);
  const busyRef = useRef(false);
  const [busy,setBusy] = useState(false);
  const [error,setError] = useState('');
  const [now,setNow] = useState(()=>Date.now());
  useEffect(()=>{
    mounted.current = true;
    const tick = ()=>setNow(Date.now());
    const timer=setInterval(tick,15000);
    window.addEventListener('focus',tick);
    return ()=>{
      mounted.current = false;
      clearInterval(timer);
      window.removeEventListener('focus',tick);
    };
  },[]);
  if (!me?.id || !Object.hasOwn(me,'dnd_until')) return null;
  const active = temporaryDndActive(me,now);

  async function change(minutes) {
    if (busyRef.current) return;
    busyRef.current=true;setBusy(true);setError('');
    try {
      await setTemporaryDnd(minutes);
      if (mounted.current) setNow(Date.now());
    } catch (err) {
      if (mounted.current) setError(err.message);
    } finally {
      busyRef.current=false;
      if (mounted.current) setBusy(false);
    }
  }

  return <>
    <div className={styles.settingField}>
      <label className={styles.settingLabel} htmlFor="temporary-dnd-duration">{tr("Не беспокоить")}</label>
      <select className={styles.language} id="temporary-dnd-duration" aria-label={tr("Включить «Не беспокоить» на")} value=""
        disabled={busy} onChange={event=>change(Number(event.target.value))}>
        <option value="" disabled>{tr("Выбрать время")}</option>
        <option value="30">{tr("30 минут")}</option>
        <option value="60">{tr("1 час")}</option>
        <option value="120">{tr("2 часа")}</option>
        <option value="480">{tr("8 часов")}</option>
        <option value="1440">{tr("24 часа")}</option>
      </select>
    </div>
    {active ? <div className={styles.settingField}>
      <span className={styles.fieldHint} role="status">{tr("Не беспокоить до {}",fmtDateTime(me.dnd_until))}</span>
      <button type="button" className={styles.permissionBtn} disabled={busy} onClick={()=>change(0)}>{tr("Выключить")}</button>
    </div> : <div className={styles.fieldHint}>{tr("Временный режим выключен")}</div>}
    <div className={styles.fieldHint}>{tr("Без звука и всплывающих уведомлений на всех устройствах. Сообщения и непрочитанные сохраняются.")}</div>
    {error && <div role="alert" className={styles.fieldHint}>{error}</div>}
  </>;
}
