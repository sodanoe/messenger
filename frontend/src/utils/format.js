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
  return d.toLocaleDateString(language, { day: 'numeric', month: 'long' });
}
