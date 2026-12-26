import { tr } from '../../../i18n';
import styles from './FormattingToolbar.module.css';

const ACTIONS = [
  ['bold','Жирный текст','B','Control+B Meta+B'],
  ['italic','Курсив','I','Control+I Meta+I'],
  ['strike','Зачёркнутый текст','S','Control+Shift+X Meta+Shift+X'],
  ['link','Ссылка',null,'Control+K Meta+K'],
  ['code','Строчный код','<>'],
  ['block','Блок кода',null],
  ['ul','Маркированный список','•≡'],
  ['ol','Нумерованный список','1≡'],
];

function FormatIcon({action,fallback}) {
  if(action==='link') return <svg aria-hidden="true" width="17" height="17" viewBox="0 0 24 24" fill="none" stroke="currentColor" strokeWidth="1.8" strokeLinecap="round" strokeLinejoin="round">
    <path d="M10 13.5l4-4M8.5 15l-1 1a3.5 3.5 0 0 1-5-5l4-4a3.5 3.5 0 0 1 5 0M15.5 9l1-1a3.5 3.5 0 0 1 5 5l-4 4a3.5 3.5 0 0 1-5 0"/>
  </svg>;
  if(action==='ol') return <svg aria-hidden="true" width="17" height="17" viewBox="0 0 24 24" fill="none" stroke="currentColor" strokeWidth="1.8" strokeLinecap="round" strokeLinejoin="round">
    <path d="M3 5l2-1v6M3 10h4M10 5h11M10 10h11M10 15h11M10 20h11M3 15h3l-3 5h4"/>
  </svg>;
  if(action==='block') return <svg aria-hidden="true" width="18" height="18" viewBox="0 0 24 24" fill="none" stroke="currentColor" strokeWidth="1.6" strokeLinecap="round" strokeLinejoin="round">
    <rect x="2.5" y="4" width="19" height="16" rx="2"/><path d="M9 9l-3 3 3 3m6-6 3 3-3 3m-2-7-2 8"/>
  </svg>;
  return fallback;
}

export function FormattingToggle({ format }) {
  return <button type="button" className={styles.toggle} aria-label={tr('Форматирование текста')}
    title={tr('Форматирование текста')} aria-expanded={format.open} aria-controls={format.id}
    disabled={format.disabled} onPointerDown={event => {
      if (document.activeElement === format.inputRef.current) event.preventDefault();
    }} onClick={format.toggle}>Aa</button>;
}

export default function FormattingToolbar({ format }) {
  return <div id={format.id} className={styles.toolbar} role="group" aria-label={tr('Панель форматирования')} hidden={!format.open}>
    {ACTIONS.map(([action,label,icon,shortcut]) => <button key={action} type="button" data-format-action={action}
      className={`${styles.action} ${styles[action] || ''}`} title={tr(label)} aria-label={tr(label)}
      aria-keyshortcuts={shortcut} disabled={format.disabled}
      onPointerDown={event => { if (document.activeElement === format.inputRef.current) event.preventDefault(); }}
      onClick={() => format.apply(action)}><FormatIcon action={action} fallback={icon}/></button>)}
  </div>;
}
