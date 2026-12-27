import { useEffect, useRef, useState } from 'react';
import { tr, useLanguage } from '../../i18n';
import useAppStore from '../../store/useAppStore';
import { setScheduledDnd } from '../../services/notificationPreferences';
import { sameDndSchedule, scheduledDndActive } from '../../utils/notificationPreferences';
import { parseTime, scheduleDraft, scheduleWrite, timeValue } from '../../utils/scheduleDraft';
import styles from './Sidebar.module.css';

function localZone() {
  try { return Intl.DateTimeFormat().resolvedOptions().timeZone || 'UTC'; }
  catch { return 'UTC'; }
}

function timeZones(selected) {
  let supported = [];
  try { supported = Intl.supportedValuesOf('timeZone'); }
  catch { /* Older clients may enter the zone manually. */ }
  return [...new Set(['UTC',localZone(),selected,...supported].filter(Boolean))].sort();
}

function TimeField({id,label,value,onChange,busy,language}) {
  return <div className={styles.settingField}>
    <div className={styles.timeLabel}>
      <label className={styles.settingLabel} htmlFor={id}>{tr(label)}</label>
      {language==='ru'&&parseTime(value)!=null&&<span className={styles.timeReadback} aria-hidden="true">{value}</span>}
    </div>
    <input type="time" className={styles.language} id={id} lang={language==='ru'?'ru-RU':'en'} value={value}
      disabled={busy} onChange={event=>onChange(event.target.value)}/>
  </div>;
}

export default function ScheduledDndSettings() {
  const language=useLanguage();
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
  const initial=scheduleDraft(schedule,localZone());
  const draft=editing?.value??initial;
  const edit=(change)=>{
    setError('');
    setEditing(previous=>({base:previous?previous.base:schedule,value:{...(previous?.value??initial),...change}}));
  };
  const cancel=()=>{setEditing(null);setError('');};
  const remoteChanged=Boolean(editing&&!sameDndSchedule(editing.base,schedule));
  const result=scheduleWrite(draft);
  const changed=result.valid&&!sameDndSchedule(result.value,schedule);
  const start=parseTime(draft.start),end=parseTime(draft.end);

  async function save() {
    if (busyRef.current||!result.valid||!changed) return;
    busyRef.current=true;setBusy(true);setError('');
    try {
      const response=await setScheduledDnd(result.value);
      if (mounted.current && response) { setEditing(null);setNow(Date.now()); }
    } catch (err) {
      if (mounted.current) setError(err.status===422?
        tr('Проверьте время и часовой пояс. Расписание не сохранено.'):
        tr('Не удалось подтвердить изменение расписания. Проверьте сохранённое состояние и повторите.'));
    } finally {
      busyRef.current=false;
      if (mounted.current) setBusy(false);
    }
  }

  return <section className={styles.scheduleSettings} aria-label={tr("Тихие часы каждый день")} data-schedule-settings="">
    <button type="button" className={styles.scheduleSwitch} role="switch" aria-checked={draft.enabled}
      aria-label={tr("Тихие часы каждый день")} aria-describedby={editing?"dnd-schedule-saved dnd-schedule-draft":"dnd-schedule-saved"} disabled={busy} onClick={()=>edit({enabled:!draft.enabled})}>
      <span>{tr("Тихие часы каждый день")}</span>
      <span className={`${styles.toggle} ${draft.enabled?styles.on:styles.off}`} aria-hidden="true"><span className={styles.toggleKnob}/></span>
    </button>
    <div role="status" id="dnd-schedule-saved" className={styles.fieldHint} data-schedule-saved="">
      <span>{tr(schedule?scheduledDndActive(me,now)?"Тихие часы сейчас активны":"Расписание включено":"Расписание выключено")}</span>
      {schedule&&editing&&<div>{timeValue(schedule.start_minute)}–{timeValue(schedule.end_minute)} · {schedule.timezone}</div>}
    </div>
    {editing&&<div className={styles.fieldHint} id="dnd-schedule-draft" data-schedule-draft="">
      {remoteChanged?tr("Расписание изменено на другом устройстве. Ваш черновик остаётся в форме."):
        draft.enabled?tr("Изменения вступят в силу после сохранения."):
        schedule?tr("Расписание останется включённым до подтверждения отключения."):
          tr("Черновик остаётся в форме. Включите переключатель, чтобы вернуться к нему.")}
    </div>}
    {draft.enabled&&<>
      <TimeField id="dnd-schedule-start" label="Начало тихих часов" value={draft.start} language={language} busy={busy} onChange={value=>edit({start:value})}/>
      <TimeField id="dnd-schedule-end" label="Конец тихих часов" value={draft.end} language={language} busy={busy} onChange={value=>edit({end:value})}/>
      <div className={styles.settingField}>
        <label className={styles.settingLabel} htmlFor="dnd-schedule-zone">{tr("Часовой пояс")}</label>
        <input className={styles.language} id="dnd-schedule-zone" list="dnd-time-zones" value={draft.timezone}
          disabled={busy} maxLength={64} onChange={event=>edit({timezone:event.target.value})}/>
        <datalist id="dnd-time-zones">{timeZones(schedule?.timezone).map(zone=><option key={zone} value={zone}/>)}</datalist>
        {draft.timezone.length>24&&<span className={styles.fieldHint} aria-hidden="true">{draft.timezone}</span>}
      </div>
      {start!=null&&start===end&&<div className={styles.fieldHint}>{tr("Начало и конец должны различаться")}</div>}
      <div className={styles.fieldHint}>{tr("Ежедневно в выбранном часовом поясе, в том числе через полночь.")}</div>
    </>}
    {error&&<div role="alert" className={styles.scheduleError}>{error}</div>}
    {(draft.enabled||schedule||editing)&&<div className={styles.scheduleActions}>
      {(draft.enabled||schedule)&&<button type="button" className={styles.saveBtn} disabled={!result.valid||!changed||busy}
        onClick={save}>{tr(draft.enabled?"Сохранить расписание":"Отключить расписание")}</button>}
      {editing&&<button type="button" className={styles.permissionBtn} disabled={busy} onClick={cancel}>{tr("Отменить изменения")}</button>}
    </div>}
  </section>;
}
