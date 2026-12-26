import { tr, useLanguage } from '../i18n';
export function initials(name) {
  return name ? name[0].toUpperCase() : '?';
}

export function normalizeDate(iso) {
  if (!iso) return iso;
  return iso.endsWith('Z') || /[+-]\d{2}:\d{2}$/.test(iso) ? iso : iso + 'Z';
}

export function fmtTime(iso) {
  return new Date(normalizeDate(iso)).toLocaleTimeString(useLanguage.getState(), {
    hour: '2-digit',
    minute: '2-digit',
  });
}

export function fmtDateTime(iso) {
  return new Date(normalizeDate(iso)).toLocaleString(useLanguage.getState(), {
    day:'numeric', month:'short', year:'numeric', hour:'2-digit', minute:'2-digit',
  });
}

export function fmtWorkspaceTime(iso) {
  return new Date(normalizeDate(iso)).toLocaleTimeString(useLanguage.getState(), {
    hour: '2-digit',
    minute: '2-digit',
    hourCycle: 'h23',
  });
}

export function fmtDay(iso, language = useLanguage.getState()) {
  const d = new Date(normalizeDate(iso));
  const now = new Date();
  if (d.toDateString() === now.toDateString()) return tr("Сегодня");
  const y = new Date(now);
  y.setDate(y.getDate() - 1);
  if (d.toDateString() === y.toDateString()) return tr("Вчера");
  return d.toLocaleDateString(language, { day: 'numeric', month: 'long', ...(d.getFullYear()!==now.getFullYear()?{year:'numeric'}:{}) });
}

export function formatBinarySize(bytes, language = useLanguage.getState()) {
  if (bytes == null) return tr('Недоступно');
  const units = ['B','KiB','MiB','GiB','TiB'];
  const index = Math.min(units.length-1, bytes > 0 ? Math.max(0, Math.floor(Math.log(bytes)/Math.log(1024))) : 0);
  const amount = new Intl.NumberFormat(language, {maximumFractionDigits:2}).format(bytes / 1024**index);
  return amount + ' ' + units[index];
}
