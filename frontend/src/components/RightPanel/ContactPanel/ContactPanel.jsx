import { tr } from '../../../i18n';
import { useEffect, useRef, useState } from 'react';
import useAppStore from '../../../store/useAppStore';
import { api } from '../../../services/api';
import { initials } from '../../../utils/format';
import { getAvatarColor } from '../../../utils/avatarColor';
import PrivateImage, { Avatar } from '../../PrivateImage';
import toast from 'react-hot-toast';
import styles from './ContactPanel.module.css';

function MuteIcon() {
  return (
    <svg width="20" height="20" viewBox="0 0 24 24" fill="none" stroke="currentColor" strokeWidth="2" strokeLinecap="round" strokeLinejoin="round">
      <path d="M18 8A6 6 0 0 0 6 8c0 7-3 9-3 9h18s-3-2-3-9"/>
      <path d="M13.73 21a2 2 0 0 1-3.46 0"/>
      <line x1="1" y1="1" x2="23" y2="23"/>
    </svg>
  );
}

function BellIcon() {
  return (
    <svg width="20" height="20" viewBox="0 0 24 24" fill="none" stroke="currentColor" strokeWidth="2" strokeLinecap="round" strokeLinejoin="round">
      <path d="M18 8A6 6 0 0 0 6 8c0 7-3 9-3 9h18s-3-2-3-9"/>
      <path d="M13.73 21a2 2 0 0 1-3.46 0"/>
    </svg>
  );
}

function BlockIcon() {
  return (
    <svg width="20" height="20" viewBox="0 0 24 24" fill="none" stroke="currentColor" strokeWidth="2" strokeLinecap="round" strokeLinejoin="round">
      <circle cx="12" cy="12" r="10"/>
      <line x1="4.93" y1="4.93" x2="19.07" y2="19.07"/>
    </svg>
  );
}

function MediaViewer({ media, index, select, close }) {
  const ref = useRef(null);
  useEffect(() => {
    const dialog = ref.current;
    dialog.showModal();
    return () => dialog.close();
  }, []);
  const item = media[index];
  function move(delta) {
    select(media[(index + delta + media.length) % media.length].id);
  }
  return (
    <dialog ref={ref} className={styles.viewer} aria-label={tr("Просмотр медиа")}
      onCancel={close} onClick={e => { if (e.target === e.currentTarget) close(); }}
      onKeyDown={e => {
        if (e.key === 'ArrowLeft') move(-1);
        if (e.key === 'ArrowRight') move(1);
      }}>
      <button className={styles.dismiss} onClick={close} aria-label={tr("Закрыть")}>✕</button>
      <PrivateImage path={item.url} alt={tr("Фото")} />
      {media.length > 1 && <>
        <button className={styles.prev} onClick={() => move(-1)} aria-label={tr("Предыдущее фото")}>‹</button>
        <button className={styles.next} onClick={() => move(1)} aria-label={tr("Следующее фото")}>›</button>
      </>}
      <span>{index + 1} / {media.length}</span>
    </dialog>
  );
}

export default function ContactPanel({ onClose, onMembers }) {
  const currentChat = useAppStore(s => s.currentChat);
  const chats = useAppStore(s => s.chats);
  const me = useAppStore(s => s.me);
  const { setChats } = useAppStore.getState();
  const group = currentChat?.type === 'group';
  const [selected, select] = useState(null);
  const [loadingMore, setLoadingMore] = useState(false);
  const [gallery, setGallery] = useState(null);
  const media = gallery?.media || [];
  const index = media.findIndex(item => item.id === selected);
  const galleryVersion = useAppStore(s => s.galleryVersion);
  const muteKey = 'muted:' + me?.id + ':' + currentChat?.id;
  const [muted, setMuted] = useState(() => localStorage.getItem(muteKey) === 'yes');
  const [blocked, setBlocked] = useState(currentChat?.contact_status === 'blocked');

  const isOnline = chats?.find((c) => c.id === currentChat?.id)?.is_online
    ?? currentChat?.is_online
    ?? false;

  useEffect(() => {
    if (!currentChat?.id) return;
    const controller = new AbortController();
    api('/chats/' + currentChat.id + '/media', 'GET', null, true, controller.signal)
      .then(data => { if (!controller.signal.aborted) setGallery(data); })
      .catch(() => { if (!controller.signal.aborted) setGallery({ error: true }); });
    return () => controller.abort();
  }, [currentChat?.id, galleryVersion]);

  async function loadMore() {
    if (loadingMore || !gallery?.next_cursor) return;
    setLoadingMore(true);
    try {
      const next = await api('/chats/' + currentChat.id + '/media?cursor=' + gallery.next_cursor);
      setGallery(previous => previous === gallery ? { ...next, media: [...media, ...next.media] } : previous);
    } catch {
      toast.error(tr("Не удалось загрузить медиа"));
    } finally {
      setLoadingMore(false);
    }
  }

  useEffect(() => {
    function onKey(e) { if (e.key === 'Escape' && index < 0) onClose(); }
    document.addEventListener('keydown', onKey);
    return () => document.removeEventListener('keydown', onKey);
  }, [onClose, index]);

  async function handleMute() {
    localStorage.setItem(muteKey, muted ? 'no' : 'yes');
    setMuted((v) => !v);
    toast.success(muted ? tr("Уведомления включены") : tr("Уведомления отключены"));
  }

  // Баг 6 — тоггл блокировки/разблокировки
  async function handleBlock() {
    if (blocked) {
      // Разблокировать
      if (!confirm(tr("Разблокировать {}?", currentChat?.name))) return;
      try {
        await api(`/contacts/${currentChat?.other_user_id}/unblock`, 'POST');
        setBlocked(false);
        setChats((await api('/chats/')).chats);
        toast.success(tr("{} разблокирован", currentChat?.name));
      } catch (e) {
        toast.error(e.message);
      }
    } else {
      // Заблокировать
      if (!confirm(tr("Заблокировать {}?", currentChat?.name))) return;
      try {
        await api(`/contacts/${currentChat?.other_user_id}/block`, 'POST');
        setBlocked(true);
        setChats((await api('/chats/')).chats);
        toast.success(tr("{} заблокирован", currentChat?.name));
      } catch (e) {
        toast.error(e.message);
      }
    }
  }

  if (!currentChat) return null;

  return (
    <div className={styles.panel} data-media-panel>
      <button className={styles.closeBtn} onClick={onClose} title={tr("Закрыть (Esc)")}>✕</button>

      <div className={styles.profileCard}>
        <div
          className={styles.avatar}
          style={{ background: getAvatarColor(currentChat.name) }}
        >
          <Avatar path={currentChat.avatar_url}>{initials(currentChat.name)}</Avatar>
          {isOnline && <div className={styles.onlineDot} />}
        </div>
        <div className={styles.name}>{currentChat.name}</div>
        <div className={styles.username}>{group ? (currentChat.channel ? tr(currentChat.channel.visibility === 'private' ? "Приватный канал" : "Публичный канал") + ' · #' + currentChat.channel.slug : tr("Закрытая группа")) : '@' + currentChat.name}</div>
        {currentChat.status && <div className={styles.username}>{currentChat.status}</div>}
        {isOnline && <div className={styles.onlineBadge}>{tr("В сети")}</div>}
      </div>

      <div className={styles.actions}>

        <button className={styles.actionItem} onClick={handleMute}>
          <div className={styles.actionIcon}>
            {muted ? <BellIcon /> : <MuteIcon />}
          </div>
          <span className={styles.actionLabel}>{muted ? tr("Включить") : tr("Без звука")}</span>
        </button>

        {group ? (
          <button className={styles.actionItem} onClick={onMembers}>
            <div className={styles.actionIcon}>#</div>
            <span className={styles.actionLabel}>{tr("Участники")}</span>
          </button>
        ) : (
        <button className={styles.actionItem} onClick={handleBlock}>
          <div className={`${styles.actionIcon} ${styles.actionDanger}`}>
            <BlockIcon />
          </div>
          <span className={`${styles.actionLabel} ${styles.actionDanger}`}>
            {blocked ? tr("Разблокировать") : tr("Заблокировать")}
          </span>
        </button>
        )}
      </div>

      <div className={styles.mediaSection}>
        <div className={styles.mediaSectionHeader}>{tr("Медиа")}</div>
        {!gallery ? <div className={styles.mediaEmpty}>{tr("Загрузка…")}</div>
          : gallery.error ? <div className={styles.mediaEmpty}>{tr("Не удалось загрузить медиа")}</div>
          : media.length === 0 ? (
          <div className={styles.mediaEmpty}>{tr("Нет общих медиафайлов")}</div>
        ) : (
          <div className={styles.mediaGrid}>
            {media.map(item => (
              <button key={item.id} className={styles.mediaCell} aria-label={tr("Открыть фото")}
                onClick={() => select(item.id)}>
                <PrivateImage path={item.url} alt={tr("Фото")} lazy loading="lazy" />
              </button>
            ))}
          </div>
        )}
        {gallery?.next_cursor && <button className={styles.more} disabled={loadingMore} onClick={loadMore}>{tr("Показать ещё")}</button>}
        {index >= 0 && <MediaViewer media={media} index={index} select={select} close={() => select(null)} />}
      </div>
    </div>
  );
}