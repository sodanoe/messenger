import { useEffect, useRef } from 'react';
import { createPortal } from 'react-dom';
import { tr } from '../../i18n';
import styles from './ActionMenu.module.css';

// One menu surface for contextual actions. Compact layouts use a reachable
// bottom sheet; desktop retains its anchored, keyboard-accessible popover.
export default function ActionMenu({ title, actions, onClose, compact = false, position, restoreFocusOnAction = false, ignoreInitialBackdropClick = false }) {
  const panel = useRef(null);
  const ignoreBackdrop = useRef(ignoreInitialBackdropClick);
  const opener = useRef(document.activeElement?.matches("button") ? document.activeElement : null);
  useEffect(() => {
    panel.current?.querySelector('button:not(:disabled)')?.focus({preventScroll:true});
  }, []);
  useEffect(() => {
    function dismiss(restore = false) {
      onClose();
      if (restore && opener.current?.isConnected) opener.current.focus({preventScroll:true});
    }
    function outside(event) {
      // A long press can synthesize a click on the newly mounted backdrop
      // on finger release. A new pointerdown always starts a distinct gesture.
      if (event.type === 'pointerdown') ignoreBackdrop.current = false;
      if (restoreFocusOnAction && opener.current?.contains(event.target)) return;
      if (!compact && panel.current && !panel.current.contains(event.target)) dismiss();
    }
    function key(event) {
      if (event.key === 'Escape') {
        event.preventDefault();
        event.stopPropagation();
        dismiss(true);
      }
      if (event.key === 'Tab' && compact && panel.current) {
        const buttons = [...panel.current.querySelectorAll('button:not(:disabled)')];
        if (!buttons.length) return;
        const first = buttons[0], last = buttons.at(-1);
        if (event.shiftKey && document.activeElement === first) {event.preventDefault(); last.focus();}
        else if (!event.shiftKey && document.activeElement === last) {event.preventDefault(); first.focus();}
      }
    }
    document.addEventListener('pointerdown', outside);
    document.addEventListener('contextmenu', outside);
    document.addEventListener('keydown', key, true);
    return () => {
      document.removeEventListener('pointerdown', outside);
      document.removeEventListener('contextmenu', outside);
      document.removeEventListener('keydown', key, true);
    };
  }, [compact, onClose, restoreFocusOnAction]);

  function choose(action, event) {
    onClose();
    if (restoreFocusOnAction && opener.current?.isConnected) opener.current.focus({preventScroll:true});
    action.run(event);
  }

  const menu = <div ref={panel} role="dialog" aria-label={title} aria-modal={compact || undefined}
    className={compact ? styles.sheet : styles.popover}
    style={compact ? undefined : {
      top: `clamp(calc(var(--app-top) + 8px), ${position.top}px, calc(var(--app-top) + var(--app-height) - 48px))`,
      ...(position.right==null?{left:position.left}:{right:position.right}),
    }}
    onTouchStart={event => event.stopPropagation()} onTouchEnd={event => event.stopPropagation()}>
    {compact && <div className={styles.heading}>
      <strong>{title}</strong>
      <button type="button" className={styles.close} aria-label={tr('Закрыть меню')} onClick={() => {
        onClose();
        if (opener.current?.isConnected) opener.current.focus({preventScroll:true});
      }}>✕</button>
    </div>}
    <div className={styles.items}>
      {actions.map(action => <button key={action.key} type="button" disabled={action.disabled}
        className={`${styles.item} ${action.danger ? styles.danger : ''}`} aria-pressed={typeof action.selected==='boolean' ? action.selected : undefined}
        onClick={event => choose(action, event)}>
        <span className={styles.icon} aria-hidden="true">{action.icon}</span>
        <span>{action.label}</span>
      </button>)}
    </div>
  </div>;
  return createPortal(compact
    ? <div className={styles.backdrop} onTouchStart={event => event.stopPropagation()} onTouchEnd={event => event.stopPropagation()}
        onClick={event => {
          if (event.target !== event.currentTarget) return;
          if (ignoreBackdrop.current) { ignoreBackdrop.current = false; return; }
          onClose();
        }}>{menu}</div>
    : menu, document.body);
}
