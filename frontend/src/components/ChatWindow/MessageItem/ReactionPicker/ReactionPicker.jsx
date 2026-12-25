import { useEffect, useRef } from 'react';
import { refreshCustomEmojis } from '../../../../services/customEmojis';
import useAppStore from '../../../../store/useAppStore';
import styles from './ReactionPicker.module.css';

const STANDARD_EMOJIS = ['👍', '❤️', '😂', '😮', '😢', '😡'];

export default function ReactionPicker({ onReact, onClose, position }) {
  const ref = useRef(null);
  const customEmojis = useAppStore(s => s.customEmojis);
  useEffect(() => { refreshCustomEmojis().catch(() => {}); }, []);

  useEffect(() => {
    const onClick = (e) => {
      if (ref.current && !ref.current.contains(e.target)) onClose();
    };
    document.addEventListener('mousedown', onClick);
    return () => document.removeEventListener('mousedown', onClick);
  }, [onClose]);

  useEffect(() => {
    const el = ref.current;
    if (!el) return;
    const onWheel = (e) => {
      if (e.deltaY === 0) return;
      e.preventDefault();
      el.scrollLeft += e.deltaY;
    };
    el.addEventListener('wheel', onWheel, { passive: false });
    return () => el.removeEventListener('wheel', onWheel);
  }, []);

  return (
    <div
      ref={ref}
      className={styles.picker}
      style={{ position: 'fixed', top: `clamp(calc(var(--app-top) + 8px), ${position.top}px, calc(var(--app-top) + var(--app-height) - 60px))`, left: position.left, zIndex: 1000 }}
    >
      <div className={styles.row}>
        {STANDARD_EMOJIS.map((emoji) => (
          <button key={emoji} className={styles.btn} onClick={() => onReact(emoji)}>
            {emoji}
          </button>
        ))}
        {customEmojis.map((e) => (
          <button
            key={e.id}
            className={styles.btn}
            title={`:${e.shortcode}:`}
            onClick={() => onReact(`:${e.shortcode}:`)}
          >
            <img src={e.url} alt={e.shortcode} className={styles.customImg} />
          </button>
        ))}
      </div>
    </div>
  );
}