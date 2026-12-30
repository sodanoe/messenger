import { useEffect, useRef } from 'react';
import { createPortal } from 'react-dom';
import { tr } from '../i18n';
import styles from './PhotoLightbox.module.css';

// Render outside the thread/message scroll container, preserving the already
// authorized, decoded image URL without an additional media request.
export default function PhotoLightbox({ src, onClose }) {
  const closeRef = useRef(null);
  const closeAction = useRef(onClose);
  useEffect(() => { closeAction.current = onClose; }, [onClose]);
  useEffect(() => {
    const previous = document.activeElement;
    closeRef.current?.focus();
    function onKey(event) {
      if (event.key === 'Escape' || event.key === 'Tab') {
        event.preventDefault();
        event.stopImmediatePropagation();
        if (event.key === 'Escape') closeAction.current();
        else closeRef.current?.focus();
      }
    }
    document.addEventListener('keydown', onKey, true);
    return () => {
      document.removeEventListener('keydown', onKey, true);
      if (previous?.isConnected) previous.focus();
    };
  }, []);
  return createPortal(
    <div className={styles.lightbox} role="dialog" aria-modal="true" aria-label={tr('Фото')}
      onClick={event => {
        event.stopPropagation();
        if (event.target === event.currentTarget) onClose();
      }}>
      <button ref={closeRef} type="button" className={styles.close} aria-label={tr('Закрыть')}
        onClick={onClose}>✕</button>
      <img src={src} alt={tr('Фото')} />
    </div>, document.body);
}
