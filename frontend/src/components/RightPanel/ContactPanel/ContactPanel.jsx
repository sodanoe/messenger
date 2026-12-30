import { tr, useLanguage } from '../../../i18n';
import { formatLastActivity } from '../../../utils/presence';
import { useCallback, useEffect, useRef, useState } from 'react';
import useAppStore from '../../../store/useAppStore';
import { api } from '../../../services/api';
import { setUserBlocked } from '../../../services/contacts';
import { closeDirectConversation } from '../../../services/chats';
import { chatMuted } from '../../../utils/notificationPreferences';
import { setChatNotifications } from '../../../services/notificationPreferences';
import { initials } from '../../../utils/format';
import { groupKind } from '../../../utils/chatPresentation';
import { getAvatarColor } from '../../../utils/avatarColor';
import PrivateImage, { Avatar } from '../../PrivateImage';
import ChatFiles from './ChatFiles';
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

const galleryItemKey=item=>`${item.id}:${item.attachment_id??""}`;

function MediaViewer({ media, index, select, close }) {
  const ref = useRef(null);
  useEffect(() => {
    const dialog = ref.current;
    dialog.showModal();
    return () => dialog.close();
  }, []);
  const item = media[index];
  function move(delta) {
    select(galleryItemKey(media[(index + delta + media.length) % media.length]));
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

export default function ContactPanel({ onClose, onMembers, focusOnOpen = false }) {
  const language = useLanguage();
  const currentChat = useAppStore(s => s.currentChat);
  const chats = useAppStore(s => s.chats);
  const me = useAppStore(s => s.me);
  const group = currentChat?.type === 'group';
  const [tab, setTab] = useState("media");
  const [selected, select] = useState(null);
  const [loadingMore, setLoadingMore] = useState(false);
  const [gallery, setGallery] = useState(null);
  const media = gallery?.media || [];
  const index = media.findIndex(item => galleryItemKey(item) === selected);
  const galleryVersion = useAppStore(s => s.galleryVersion);
  const [muteBusy, setMuteBusy] = useState(false);
  const blocked = currentChat?.contact_status === 'blocked';
  const [blockBusy, setBlockBusy] = useState(false);
  const [closeBusy, setCloseBusy] = useState(false);
  const panel = useRef(null);
  const closeButton = useRef(null);
  const opener = useRef(null);

  useEffect(() => {
    const active = document.activeElement;
    if (!opener.current && active?.matches('button') && active !== closeButton.current) opener.current = active;
    if (focusOnOpen) closeButton.current?.focus({preventScroll: true});
  }, [focusOnOpen]);

  const closeFromControl = useCallback(() => {
    onClose();
    if (opener.current?.isConnected) opener.current.focus({preventScroll: true});
  }, [onClose]);

  const liveChat = chats.find(c => c.id === currentChat?.id);
  const muted = chatMuted(me,liveChat ?? currentChat);
  const peerInactive = (liveChat ?? currentChat)?.peer_active === false;
  const isOnline = !peerInactive && Boolean(liveChat?.is_online);
  const lastActivity = !isOnline && !group && !peerInactive ? formatLastActivity(liveChat?.last_seen_at, language) : null;

  useEffect(() => {
    if (!currentChat?.id || tab !== "media") return;
    const controller = new AbortController();
    api('/chats/' + currentChat.id + '/media', 'GET', null, true, controller.signal)
      .then(data => { if (!controller.signal.aborted) setGallery(data); })
      .catch(() => { if (!controller.signal.aborted) setGallery({ error: true }); });
    return () => controller.abort();
  }, [currentChat?.id, galleryVersion, tab]);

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
    function onKey(e) {
      if (e.key !== 'Escape' || index >= 0) return;
      if (panel.current?.contains(document.activeElement)) closeFromControl();
      else onClose();
    }
    document.addEventListener('keydown', onKey);
    return () => document.removeEventListener('keydown', onKey);
  }, [onClose, closeFromControl, index]);

  async function handleMute() {
    if (!me?.id || !currentChat?.id || muteBusy) return;
    setMuteBusy(true);
    try {
      const data = await setChatNotifications(currentChat.id,!muted);
      if (data) toast.success(tr(data.notifications_muted ? "Уведомления отключены" : "Уведомления включены"));
    } catch (error) { toast.error(error.message); }
    finally { setMuteBusy(false); }
  }

  async function handleBlock() {
    if (blockBusy || !currentChat?.other_user_id) return;
    if (!confirm(tr(blocked ? "Разблокировать {}?" : "Заблокировать {}?", currentChat.name))) return;
    setBlockBusy(true);
    try {
      await setUserBlocked(currentChat.other_user_id, !blocked);
      toast.success(tr(blocked ? "{} разблокирован" : "{} заблокирован", currentChat.name));
    } catch (error) {
      toast.error(error.message);
    } finally {
      setBlockBusy(false);
    }
  }

  async function closeDialog() {
    if (closeBusy || !currentChat?.id) return;
    const chatId = currentChat.id;
    setCloseBusy(true);
    try {
      if (await closeDirectConversation(chatId)) toast.success(tr("Диалог закрыт только у вас. История сохранена."));
    } catch (error) {
      toast.error(error.message);
    } finally {
      setCloseBusy(false);
    }
  }

  if (!currentChat) return null;

  return (
    <div ref={panel} className={styles.panel} data-media-panel>
      <div className={styles.closeAnchor}>
        <button type="button" ref={closeButton} className={styles.closeBtn} onClick={closeFromControl}
          title={tr("Закрыть (Esc)")} aria-label={tr("Закрыть (Esc)")}>✕</button>
      </div>

      <div className={styles.profileCard}>
        <div
          className={styles.avatar}
          style={{ background: getAvatarColor(currentChat.name) }}
        >
          <Avatar path={currentChat.avatar_url}>{initials(currentChat.name)}</Avatar>
          {isOnline && <div className={styles.onlineDot} />}
        </div>
        <div className={styles.name}>{currentChat.name}</div>
        <div className={styles.username}>{group ? groupKind(currentChat.channel,true) : '@' + currentChat.name}</div>
        {!peerInactive && currentChat.status && <div className={styles.username}>{currentChat.status}</div>}
        {peerInactive && <div className={styles.username}>{tr("Аккаунт деактивирован")}</div>}
        {!peerInactive && (liveChat ?? currentChat)?.peer_is_bot && <div className={styles.username}>{tr('Бот')}</div>}
        {isOnline && <div className={styles.onlineBadge}>{tr("В сети")}</div>}
        {lastActivity && <div className={styles.username}>{tr(lastActivity.today ? "Был(а) сегодня в {}" : "Был(а) в сети {}", lastActivity.time)}</div>}
      </div>

      <div className={styles.actions}>

        <button className={styles.actionItem} onClick={handleMute} disabled={!me?.id || muteBusy}
          aria-label={tr(muted ? "Включить уведомления чата" : "Отключить уведомления чата")} aria-pressed={muted}>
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
        ) : currentChat.other_user_id ? (
        <button className={styles.actionItem} onClick={handleBlock} disabled={blockBusy}>
          <div className={`${styles.actionIcon} ${styles.actionDanger}`}>
            <BlockIcon />
          </div>
          <span className={`${styles.actionLabel} ${styles.actionDanger}`}>
            {blocked ? tr("Разблокировать") : tr("Заблокировать")}
          </span>
        </button>
        ) : null}
        {!group && <button className={styles.actionItem} onClick={closeDialog} disabled={closeBusy}
          title={tr("Диалог закрывается только у вас, история сохраняется")}>
          <div className={styles.actionIcon} aria-hidden="true">×</div>
          <span className={styles.actionLabel}>{tr("Закрыть диалог")}</span>
        </button>}
      </div>

      <div className={styles.mediaSection}>
        <div className={styles.mediaTabs} role="group" aria-label={tr("Вложения чата")}>
          <button type="button" aria-pressed={tab === "media"} onClick={() => setTab("media")}>{tr("Медиа")}</button>
          <button type="button" aria-pressed={tab === "files"} onClick={() => {select(null); setTab("files");}}>{tr("Файлы")}</button>
        </div>
        {tab === "files" ? <ChatFiles key={currentChat.id} chatId={currentChat.id} onJump={item => {
          useAppStore.getState().requestMessageJump(currentChat.id,item.message_id,item.thread_root_id);
          onClose();
        }} /> : <>
        {!gallery ? <div className={styles.mediaEmpty}>{tr("Загрузка…")}</div>
          : gallery.error ? <div className={styles.mediaEmpty}>{tr("Не удалось загрузить медиа")}</div>
          : media.length === 0 ? (
          <div className={styles.mediaEmpty}>{tr("Нет общих медиафайлов")}</div>
        ) : (
          <div className={styles.mediaGrid}>
            {media.map(item => (
              <button key={galleryItemKey(item)} className={styles.mediaCell} aria-label={tr("Открыть фото")}
                onClick={() => select(galleryItemKey(item))}>
                <PrivateImage path={item.url} alt={tr("Фото")} lazy loading="lazy" />
              </button>
            ))}
          </div>
        )}
        {gallery?.next_cursor && <button className={styles.more} disabled={loadingMore} onClick={loadMore}>{tr("Показать ещё")}</button>}
        {index >= 0 && <MediaViewer media={media} index={index} select={select} close={() => select(null)} />}
        </>}
      </div>
    </div>
  );
}