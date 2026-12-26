import { tr } from '../../../i18n';
import styles from './FormattingToolbar.module.css';

const ACTIONS = [
  ['bold','Жирный текст','B','Control+B Meta+B'],
  ['italic','Курсив','I','Control+I Meta+I'],
  ['strike','Зачёркнутый текст','S','Control+Shift+X Meta+Shift+X'],
  ['link','Ссылка','↗','Control+K Meta+K'],
  ['code','Строчный код','<>'],
  ['block','Блок кода','```'],
  ['ul','Маркированный список','•≡'],
  ['ol','Нумерованный список','1≡'],
];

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
      onClick={() => format.apply(action)}>{icon}</button>)}
  </div>;
}
