export function formatLastActivity(value, language, now = new Date()) {
  if (!value) return null;
  const date = new Date(value);
  if (!Number.isFinite(date.getTime())) return null;
  const locale = language === 'en' ? 'en-GB' : 'ru-RU';
  const time = new Intl.DateTimeFormat(locale, {hour:'2-digit', minute:'2-digit', hour12:false}).format(date);
  if (date.toDateString() === now.toDateString()) return {today:true, time};
  const day = new Intl.DateTimeFormat(locale, {
    day:'numeric', month:'short', ...(date.getFullYear() === now.getFullYear() ? {} : {year:'numeric'}),
  }).format(date);
  return {today:false, time:`${day}, ${time}`};
}
