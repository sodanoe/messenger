// The server schedule controls notifications. A local draft only describes
// the next explicit write; hiding its controls is not a request to disable it.
export function timeValue(minutes) {
  return `${String(Math.floor(minutes/60)).padStart(2,'0')}:${String(minutes%60).padStart(2,'0')}`;
}
export function parseTime(value) {
  if (!/^\d{2}:\d{2}$/.test(value)) return null;
  const [hours,minutes]=value.split(':').map(Number);
  return hours<24&&minutes<60?hours*60+minutes:null;
}
export function scheduleDraft(saved,timezone) {
  const fallback=saved??{start_minute:22*60,end_minute:8*60,timezone};
  return {enabled:Boolean(saved),start:timeValue(fallback.start_minute),end:timeValue(fallback.end_minute),timezone:fallback.timezone};
}
export function scheduleWrite(draft) {
  if(!draft.enabled)return {valid:true,value:null};
  const start=parseTime(draft.start),end=parseTime(draft.end),timezone=draft.timezone.trim();
  if(start==null||end==null||start===end||!timezone)return {valid:false};
  return {valid:true,value:{start_minute:start,end_minute:end,timezone}};
}
