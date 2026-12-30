import { tr, useLanguage } from '../../../../i18n';
import { useEffect, useRef, useState } from 'react';
import useAppStore from '../../../../store/useAppStore';
import { api } from '../../../../services/api';
import { refreshCustomEmojis } from '../../../../services/customEmojis';
import EmojiPicker from '../../../EmojiPicker';
import LocalGifPicker from '../../../LocalGifPicker/LocalGifPicker';
import GiphySearchPanel from '../../../LocalGifPicker/GiphySearchPanel';
import { pickerCustomEmojis, pickerEmojiValue } from '../../../../utils/emojiPicker';
import styles from './QuickEmojiBar.module.css';
import toast from 'react-hot-toast';

export default function QuickEmojiBar({ onSelect, onClose, position, onGif, onGiphyLink, gifDisabled = false }) {
  const language = useLanguage();
  const ref = useRef(null);
  const fileInputRef = useRef(null);
  const rawEmojis = useAppStore(s => s.customEmojis);
  const accountId = useAppStore(s => s.me?.id);
  const [showGifs, setShowGifs] = useState(false);
  const [showGiphy,setShowGiphy]=useState(false);
  const customEmojis = pickerCustomEmojis(rawEmojis, tr("Стикеры"));
  useEffect(() => { refreshCustomEmojis().catch(() => {}); }, []);
  const [showManager, setShowManager] = useState(false);
  const [shortcode, setShortcode] = useState('');
  const [pendingFile, setPendingFile] = useState(null);
  const [pendingPreview, setPendingPreview] = useState(null);
  const [isDragging, setIsDragging] = useState(false);


  async function loadEmojis() {
    try {
      await refreshCustomEmojis(true);
    } catch (e) {
      toast.error(e.message);
    }
  }

  async function handleDelete(emojiId) {
    try {
      await api(`/emojis/${emojiId}`, 'DELETE');
      toast.success(tr("Удалено"));
      loadEmojis();
    } catch {
      toast.error(tr("Ошибка удаления"));
    }
  }

  function handleFileSelect(file) {
    if (!file) return;
    setPendingFile(file);
    const reader = new FileReader();
    reader.onload = (e) => setPendingPreview(e.target.result);
    reader.readAsDataURL(file);
  }

  async function handleUpload() {
    if (!pendingFile || !shortcode.trim()) {
      toast.error(tr("Выбери файл и введи название"));
      return;
    }
    const formData = new FormData();
    formData.append('file', pendingFile);
    formData.append('shortcode', shortcode.trim());
    try {
      await api('/emojis/', 'POST', formData);
      toast.success(tr("Загружено!"));
      setPendingFile(null);
      setPendingPreview(null);
      setShortcode('');
      loadEmojis();
    } catch (error) {
      toast.error(error.message);
    }
  }

  useEffect(() => {
    const onClick = (e) => {
      if (ref.current && !ref.current.contains(e.target)) onClose();
    };
    const onKey = e => { if (e.key === 'Escape') onClose(); };
    document.addEventListener('mousedown', onClick);
    document.addEventListener('keydown', onKey);
    return () => { document.removeEventListener('mousedown', onClick); document.removeEventListener('keydown', onKey); };
  }, [onClose]);

  const handleSelect = (emoji) => {
    const value = pickerEmojiValue(emoji);
    if (!value) return;
    onSelect(value);
    onClose();
  };

  return (
    <div
      ref={ref}
      className={styles.popover}
      style={{ "--picker-top": position.top + "px", "--picker-left": position.left + "px" }}
    >
      <div className={styles.pickerHeader}><strong>{tr("Эмодзи")}</strong><button type="button" aria-label={tr("Закрыть эмодзи")} onClick={onClose}>✕</button></div>
      {showGiphy ? <GiphySearchPanel onClose={()=>setShowGiphy(false)} onInsert={onGiphyLink?url=>{if(!gifDisabled&&onGiphyLink(url)!==false)onClose();}:null}/> : showGifs ? <LocalGifPicker accountId={accountId} disabled={gifDisabled} onPick={file => {
        if (!gifDisabled && onGif) { onGif(file); onClose(); }
      }} onClose={()=>setShowGifs(false)} /> : !showManager ? (
        <>
          <EmojiPicker key={language} language={language} custom={customEmojis} onSelect={handleSelect} />
          <div className={styles.uploadRow}>
            {onGif && accountId && <button type="button" className={styles.uploadBtn} disabled={gifDisabled} onClick={()=>setShowGifs(true)}>{tr('Мои GIF')}</button>}
            {onGif && accountId && <button type="button" className={styles.uploadBtn} disabled={gifDisabled} onClick={()=>setShowGiphy(true)}>{tr('Поиск GIPHY')}</button>}
            <button className={styles.uploadBtn} onClick={() => setShowManager(true)}>
              {tr("+ Управление стикерами")}
            </button>
          </div>
        </>
      ) : (
        <div className={styles.manager}>
          <div className={styles.managerHeader}>
            <button className={styles.backBtn} onClick={() => setShowManager(false)}>←</button>
            <span>{tr("Стикеры организации")}</span>
          </div>

          <div className={styles.stickerGrid}>
            {rawEmojis.length === 0 && (
              <div className={styles.empty}>{tr("Стикеров пока нет")}</div>
            )}
            {rawEmojis.map((e) => (
              <div key={e.shortcode} className={styles.stickerItem}>
                <img src={e.url} alt={e.shortcode} className={styles.stickerThumb} />
                <div className={styles.stickerName}>{e.shortcode}</div>
                {e.can_delete && <button
                  className={styles.deleteBtn}
                  onClick={() => handleDelete(e.id)}
                  title={tr("Удалить")}
                >
                  ✕
                </button>}
              </div>
            ))}
          </div>

          <div className={styles.divider} />

          <div className={styles.addSection}>
            <div className={styles.addLabel}>{tr("Добавить стикер")}</div>

            <div
              className={`${styles.dropZone} ${isDragging ? styles.dragging : ''} ${pendingPreview ? styles.hasPreview : ''}`}
              onClick={() => fileInputRef.current.click()}
              onDragOver={(e) => { e.preventDefault(); setIsDragging(true); }}
              onDragLeave={() => setIsDragging(false)}
              onDrop={(e) => {
                e.preventDefault();
                setIsDragging(false);
                const f = e.dataTransfer.files[0];
                if (f) handleFileSelect(f);
              }}
            >
              {pendingPreview ? (
                <img src={pendingPreview} alt="preview" className={styles.dropPreview} />
              ) : (
                <>
                  <div className={styles.dropIcon}>
                    <svg width="24" height="24" viewBox="0 0 24 24" fill="none" stroke="currentColor" strokeWidth="1.5" strokeLinecap="round" strokeLinejoin="round">
                      <path d="M21 15v4a2 2 0 01-2 2H5a2 2 0 01-2-2v-4"/>
                      <polyline points="17 8 12 3 7 8"/>
                      <line x1="12" y1="3" x2="12" y2="15"/>
                    </svg>
                  </div>
                  <div className={styles.dropText}>{tr("Нажми или перетащи файл")}</div>
                  <div className={styles.dropHint}>PNG, JPG, GIF, WebP</div>
                </>
              )}
            </div>
            <input
              type="file"
              ref={fileInputRef}
              onChange={(e) => handleFileSelect(e.target.files[0])}
              style={{ display: 'none' }}
              accept="image/png,image/jpeg,image/gif,image/webp"
            />

            <input
              type="text"
              className={styles.nameInput}
              placeholder={tr("Название (например: cat_dance)")}
              value={shortcode}
              onChange={(e) => setShortcode(e.target.value.replace(/[^a-zA-Z0-9_]/g, ''))}
              onKeyDown={(e) => { if (e.key === 'Enter') handleUpload(); }}
            />

            <button
              className={styles.uploadSubmitBtn}
              onClick={handleUpload}
              disabled={!pendingFile || !shortcode.trim()}
            >
              {tr("Загрузить")}
            </button>
          </div>
        </div>
      )}
    </div>
  );
}