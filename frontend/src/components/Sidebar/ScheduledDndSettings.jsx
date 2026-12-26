import { useEffect, useRef, useState } from 'react';
import { tr, useLanguage } from '../../i18n';
import useAppStore from '../../store/useAppStore';
import { setScheduledDnd } from '../../services/notificationPreferences';
import { scheduledDndActive } from '../../utils/notificationPreferences';
import styles from './Sidebar.module.css';

function localZone() {
  try { return Intl.DateTimeFormat().resolvedOptions().timeZone || 'UTC'; }
  catch { return 'UTC'; }
}

function timeValue(minutes) {
  return `${String(Math.floor(minutes/60)).padStart(2,'0')}:${String(minutes%60).padStart(2,'0')}`;
}

function parseTime(value) {
  if (!/^\d{2}:\d{2}$/.test(value)) return null;
  const [hours,minutes] = value.split(':').map(Number);
  return hours < 24 && minutes < 60 ? hours*60+minutes : null;
}

function timeZones(selected) {
  let supported = [];
  try { supported = Intl.supportedValuesOf('timeZone'); }
  catch { /* Older clients may enter the zone manually. */ }
  return [...new Set(['UTC',localZone(),selected,...supported].filter(Boolean))].sort();
}

export default function ScheduledDndSettings() {
  useLanguage();
  const me = useAppStore(s=>s.me);
  const mounted = useRef(true), busyRef = useRef(false);
  const [editing,setEditing] = useState(null);
  const [busy,setBusy] = useState(false);
  const [error,setError] = useState('');
  const [now,setNow] = useState(()=>Date.now());
  useEffect(()=>{
    mounted.current=true;
    const tick=()=>setNow(Date.now());
    const timer=setInterval(tick,15000);
    window.addEventListener('focus',tick);
    return ()=>{mounted.current=false;clearInterval(timer);window.removeEventListener('focus',tick);};
  },[]);
  if (!me?.id || !Object.hasOwn(me,'dnd_schedule')) return null;
  const schedule=me.dnd_schedule;
  const fallback=schedule ?? {start_minute:22*60,end_minute:8*60,timezone:localZone()};
  const draft=editing?.id === me.id ? editing.value :
    {start:timeValue(fallback.start_minute),end:timeValue(fallback.end_minute),timezone:fallback.timezone};
  const setField=(field,value)=>setEditing({id:me.id,value:{...draft,[field]:value}});
  const start=parseTime(draft.start),end=parseTime(draft.end);
  const valid=start != null && end != null && start !== end && Boolean(draft.timezone.trim());

  async function save(value) {
    if (busyRef.current) return;
    busyRef.current=true;setBusy(true);setError('');
    try {
      const result=await setScheduledDnd(value);
      if (mounted.current && result) { setEditing(null);setNow(Date.now()); }
    } catch (err) {
      if (mounted.current) setError(err.message);
    } finally {
      busyRef.current=false;
      if (mounted.current) setBusy(false);
    }
  }

  return <>
    <div className={styles.settingRow}>
      <span className={styles.settingLabel}>{tr("Тихие часы каждый день")}</span>
      <span className={styles.fieldHint} role="status">{tr(schedule ?
        scheduledDndActive(me,now) ? "Тихие часы сейчас активны" : "Расписание включено" : "Расписание выключено")}</span>
    </div>
    <div className={styles.settingRow}>
      <label className={styles.settingLabel} htmlFor="dnd-schedule-start">{tr("Начало тихих часов")}</label>
      <input type="time" className={styles.language} id="dnd-schedule-start" value={draft.start} disabled={busy}
        onChange={event=>setField('start',event.target.value)}/>
    </div>
    <div className={styles.settingRow}>
      <label className={styles.settingLabel} htmlFor="dnd-schedule-end">{tr("Конец тихих часов")}</label>
      <input type="time" className={styles.language} id="dnd-schedule-end" value={draft.end} disabled={busy}
        onChange={event=>setField('end',event.target.value)}/>
    </div>
    <div className={styles.settingRow}>
      <label className={styles.settingLabel} htmlFor="dnd-schedule-zone">{tr("Часовой пояс")}</label>
      <input className={styles.language} id="dnd-schedule-zone" list="dnd-time-zones" value={draft.timezone}
        disabled={busy} maxLength={64} onChange={event=>setField('timezone',event.target.value)}/>
      <datalist id="dnd-time-zones">{timeZones(fallback.timezone).map(zone=><option key={zone} value={zone}/>)}</datalist>
    </div>
    <div className={`${styles.settingRow} ${styles.scheduleActions}`}>
      <button type="button" className={styles.permissionBtn} disabled={!valid || busy}
        onClick={()=>save({start_minute:start,end_minute:end,timezone:draft.timezone.trim()})}>{tr("Сохранить расписание")}</button>
      {schedule && <button type="button" className={styles.permissionBtn} disabled={busy}
        onClick={()=>save(null)}>{tr("Отключить расписание")}</button>}
    </div>
    {start != null && start === end && <div className={styles.fieldHint}>{tr("Начало и конец должны различаться")}</div>}
    <div className={styles.fieldHint}>{tr("Расписание действует ежедневно в выбранном часовом поясе, в том числе через полночь.")}</div>
    {error && <div role="alert" className={styles.fieldHint}>{error}</div>}
  </>;
}
