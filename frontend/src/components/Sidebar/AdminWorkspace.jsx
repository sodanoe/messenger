import { lazy, Suspense, useEffect, useRef } from 'react';
import brand from '../../branding.json';
import { tr, useLanguage } from '../../i18n';
import DeferredBoundary from '../DeferredBoundary';
import { requestApplicationReload } from '../../services/appReload';
import BuildVersion from '../BuildVersion';
import styles from './AdminWorkspace.module.css';

const AdminPanel = lazy(() => import('./AdminPanel'));

export default function AdminWorkspace({onClose}) {
  useLanguage();
  const panel = useRef(null);
  const close = useRef(null);
  useEffect(() => close.current?.focus({preventScroll:true}), []);

  function keydown(event) {
    if (event.key === 'Escape') {
      event.preventDefault();
      event.stopPropagation();
      onClose();
    } else if (event.key === 'Tab') {
      const controls = [...panel.current.querySelectorAll('button:not(:disabled), input:not(:disabled), select:not(:disabled), textarea:not(:disabled), a[href], [tabindex="0"]')]
        .filter(node => node.getClientRects().length);
      const first = controls[0], last = controls.at(-1);
      if (event.shiftKey && document.activeElement === first) {
        event.preventDefault();
        last?.focus();
      } else if (!event.shiftKey && document.activeElement === last) {
        event.preventDefault();
        first?.focus();
      }
    }
  }

  return <section ref={panel} className={styles.workspace} role="dialog" aria-modal="true"
    aria-labelledby="admin-title" onKeyDown={keydown}>
    <header className={styles.header}>
      <button ref={close} type="button" className={styles.back} onClick={onClose} aria-label={tr("Вернуться в {}",brand.name)}>
        <span aria-hidden="true">←</span><span className={styles.backText}>{brand.name}</span>
      </button>
      <div className={styles.identity}>
        <span className={styles.eyebrow}>{tr("Администрирование сервера")}</span>
        <h1 id="admin-title">{tr("Админ-панель")}</h1>
      </div>
      <div className={styles.version}><BuildVersion /></div>
    </header>
    <DeferredBoundary fallback={<div className={styles.fallback} role="alert">
      <p>{tr("Не удалось загрузить раздел. Обновите приложение и попробуйте снова.")}</p>
      <button type="button" onClick={() => requestApplicationReload()}>{tr("Обновить приложение")}</button>
    </div>}>
      <Suspense fallback={<p role="status" className={styles.fallback}>{tr("Загрузка…")}</p>}>
        <AdminPanel />
      </Suspense>
    </DeferredBoundary>
  </section>;
}
