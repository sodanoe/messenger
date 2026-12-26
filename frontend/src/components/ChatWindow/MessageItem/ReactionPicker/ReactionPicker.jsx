import { useEffect, useRef } from 'react';
import { tr, useLanguage } from '../../../../i18n';
import { refreshCustomEmojis } from '../../../../services/customEmojis';
import useAppStore from '../../../../store/useAppStore';
import EmojiPicker from '../../../EmojiPicker';
import { pickerCustomEmojis, pickerEmojiValue } from '../../../../utils/emojiPicker';
import styles from './ReactionPicker.module.css';

const STANDARD_EMOJIS = ['👍', '❤️', '😂', '😮', '😢', '😡'];

export default function ReactionPicker({ onReact, onClose, position }) {
  const language = useLanguage();
  const ref = useRef(null);
  const closeRef = useRef(null);
  const opener = useRef(null);
  const customEmojis = useAppStore(s => s.customEmojis);
  const adminCovered = useAppStore(s => s.adminWorkspaceOpen);
  useEffect(() => { refreshCustomEmojis().catch(() => {}); }, []);
  useEffect(() => {
    opener.current = document.activeElement;
    closeRef.current?.focus({preventScroll:true});
  }, []);
  useEffect(() => {
    if (adminCovered) onClose();
  }, [adminCovered, onClose]);

  function restoreFocus() {
    const target = opener.current;
    requestAnimationFrame(() => { if (target?.isConnected && !useAppStore.getState().adminWorkspaceOpen) target.focus({preventScroll:true}); });
  }

  function dismiss() {
    onClose();
    restoreFocus();
  }

  function choose(value) {
    if (!value) return;
    onReact(value);
    restoreFocus();
  }

  useEffect(() => {
    const onOutside = event => {
      if (ref.current && !ref.current.contains(event.target)) onClose();
    };
    document.addEventListener('pointerdown', onOutside);
    return () => document.removeEventListener('pointerdown', onOutside);
  }, [onClose]);

  const fallback = customEmojis.length ? <div className={styles.customGrid}>
    {customEmojis.map(item => <button key={item.id} type="button" className={styles.btn}
      aria-label={`:${item.shortcode}:`} title={`:${item.shortcode}:`} onClick={() => choose(`:${item.shortcode}:`)}>
      <img src={item.url} alt="" className={styles.customImg}/>
    </button>)}
  </div> : null;

  return (
    <div ref={ref} className={styles.picker} role="dialog" aria-label={tr("Выбрать реакцию")}
      style={{"--picker-top":position.top + "px","--picker-left":position.left + "px"}}
      onKeyDown={event => {
        if (event.key === 'Escape') {
          event.preventDefault();
          event.stopPropagation();
          dismiss();
        }
      }}
      onTouchStart={event => event.stopPropagation()} onTouchEnd={event => event.stopPropagation()}>
      <header className={styles.header}>
        <strong>{tr("Выбрать реакцию")}</strong>
        <button ref={closeRef} type="button" className={styles.close} aria-label={tr("Закрыть выбор реакции")} onClick={dismiss}>✕</button>
      </header>
      <div className={styles.row} role="group" aria-label={tr("Популярные реакции")}>
        {STANDARD_EMOJIS.map(emoji => (
          <button key={emoji} type="button" className={styles.btn} onClick={() => choose(emoji)}>{emoji}</button>
        ))}
      </div>
      <EmojiPicker key={language} language={language} custom={pickerCustomEmojis(customEmojis,tr("Стикеры"))}
        onSelect={emoji => choose(pickerEmojiValue(emoji))} failedContent={fallback}/>
    </div>
  );
}
