// Interpret date inputs as local calendar days. Using local midnight for
// each boundary (rather than adding 24h) handles daylight-saving changes.
export function localDateBoundary(value, nextDay = false) {
  if (!value) return null;
  const match = /^(\d{4})-(\d{2})-(\d{2})$/.exec(value);
  if (!match) return null;
  const [year,month,day] = match.slice(1).map(Number);
  if (year < 1) return null;
  const date = new Date(0);
  date.setHours(0,0,0,0);
  date.setFullYear(year,month-1,day);
  if (date.getFullYear() !== year || date.getMonth() !== month-1 || date.getDate() !== day) return null;
  if (nextDay) date.setDate(date.getDate()+1);
  return date.toISOString();
}

export function buildSearchFilters({sender = '',from = '',to = '',attachment = ''}) {
  const since = localDateBoundary(from);
  const until = localDateBoundary(to,true);
  const normalizedSender = sender.trim().replace(/^@/,'').trim();
  return {
    filters:{
      ...(normalizedSender ? {sender:normalizedSender} : {}),
      ...(since ? {since} : {}),
      ...(until ? {until} : {}),
      ...(attachment ? {attachment} : {}),
    },
    invalid:Boolean(from && !since || to && !until || since && until && since >= until),
  };
}
