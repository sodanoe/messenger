import { tr } from '../../../i18n';
import { useCallback, useEffect, useRef, useState } from 'react';
import useAppStore from '../../../store/useAppStore';
import {
  getGroupMembers,
  inviteMember,
  removeMember,
  leaveGroup,
  deleteGroup,
} from '../../../services/groups';
import { api, IMAGE_ACCEPT } from '../../../services/api';
import { leaveChannel, transferChannelOwnership } from '../../../services/channels';
import { getContacts } from '../../../services/contacts';
import { Avatar } from '../../PrivateImage';
import { initials } from '../../../utils/format';
import { groupIcon, groupKind } from '../../../utils/chatPresentation';
import toast from 'react-hot-toast';
import styles from './GroupInfoModal.module.css';

export default function GroupInfoModal({ onClose }) {
  const currentChat = useAppStore(s => s.currentChat);
  const me = useAppStore(s => s.me);
  const contacts = useAppStore(s => s.contacts);
  const chats = useAppStore(s => s.chats);
  const { setContacts, setChats, clearCurrentChat } = useAppStore.getState();
  const modalRef=useRef(null);
  const [members, setMembers] = useState([]);
  const [inviteInput, setInviteInput] = useState('');
  const [transferBusy, setTransferBusy] = useState(false);

  const groupId = currentChat?.id;

  useEffect(() => {
    const previous=document.activeElement;
    modalRef.current?.querySelector('button')?.focus();
    return () => { if (previous?.isConnected) previous.focus(); };
  }, []);
  useEffect(() => {
    const onKey = event => {
      if (event.key === 'Escape') {event.preventDefault();onClose();return;}
      if (event.key !== 'Tab') return;
      const focusable=[...(modalRef.current?.querySelectorAll('button:not([disabled]), input:not([hidden]):not([disabled]), select:not([disabled]), textarea:not([disabled]), a[href]') || [])];
      if (!focusable.length) return;
      const first=focusable[0],last=focusable.at(-1);
      if (event.shiftKey && document.activeElement===first) {event.preventDefault();last.focus();}
      else if (!event.shiftKey && document.activeElement===last) {event.preventDefault();first.focus();}
    };
    document.addEventListener('keydown', onKey);
    return () => document.removeEventListener('keydown', onKey);
  }, [onClose]);

  const loadMembers = useCallback(() => getGroupMembers(groupId)
    .then(data => setMembers(data?.members || (Array.isArray(data) ? data : [])))
    .catch(error => toast.error(error.message)), [groupId]);

  useEffect(() => {
    if (!groupId) return;
    loadMembers();
    getContacts().then(setContacts).catch(e => toast.error(e.message));
  }, [groupId, loadMembers, setContacts]);

  const getName = (obj) => {
    if (obj?.username && obj.username !== tr("Неизвестный")) return obj.username;
    const userId = obj?.contact_user_id || obj?.user_id || obj?.id;
    const foundInChats = (chats || []).find((c) => c.other_user_id === userId);
    if (foundInChats?.name) return foundInChats.name;
    return userId ? tr("Юзер #{}", userId) : tr("Неизвестный");
  };

  const getUserId = (obj) => obj?.contact_user_id || obj?.user_id || obj?.id;

  async function refreshChats() {
    try {
      const data = await api('/chats/', 'GET');
      if (data?.chats) setChats(data.chats);
    } catch (error) { toast.error(error.message); }
  }

  async function uploadPhoto(event) {
    const file = event.target.files?.[0];
    event.target.value = '';
    if (!file) return;
    const body = new FormData();
    body.append('file', file);
    try {
      await api('/chats/' + groupId + '/avatar', 'POST', body);
      await refreshChats();
      toast.success(tr("Фото группы обновлено"));
    } catch (error) {
      toast.error(error.message);
    }
  }

  async function deletePhoto() {
    if (!confirm(tr("Удалить текущее фото группы?"))) return;
    try {
      const path = '/chats/' + groupId + '/avatar';
      const avatar = await api(path);
      if (avatar.url !== currentChat?.avatar_url) throw new Error(tr("Фото изменилось. Откройте группу заново"));
      await api(path + '/' + avatar.id, 'DELETE');
      await refreshChats();
      toast.success(tr("Фото группы удалено"));
    } catch (error) {
      toast.error(error.message);
    }
  }

  async function doInvite(contact) {
    const userId = getUserId(contact);
    if (!userId && !inviteInput) return;
    try {
      if (userId) {
        await inviteMember(groupId, userId);
      } else {
        const found = (contacts || []).find(
          (c) => getName(c).toLowerCase() === inviteInput.trim().toLowerCase(),
        );
        if (found) {
          await inviteMember(groupId, getUserId(found));
        } else {
          toast.error(tr("Пользователь не найден"));
          return;
        }
      }
      setInviteInput('');
      toast.success(tr("Добавлен"));
      await loadMembers();
    } catch (e) {
      toast.error(e.message);
    }
  }

  async function doRemove(uId, uName) {
    if (!confirm(tr("Удалить {} из группы?", uName))) return;
    try {
      await removeMember(groupId, uId);
      toast.success(tr("{} удалён", uName));
      await loadMembers();
    } catch (e) {
      toast.error(e.message);
    }
  }

  async function doLeave() {
    if (!confirm(tr(currentChat?.channel ? "Покинуть канал?" : "Покинуть группу?"))) return;
    try {
      if (currentChat?.channel) await leaveChannel(groupId);
      else await leaveGroup(groupId, me?.id);
      await refreshChats();
      clearCurrentChat();
      onClose();
    } catch (e) {
      toast.error(e.message);
    }
  }

  async function doDelete() {
    if (!confirm(tr(currentChat?.channel ? "Удалить канал необратимо?" : "Удалить группу необратимо?"))) return;
    try {
      await deleteGroup(groupId);
      await refreshChats();
      toast.success(tr("Группа удалена"));
      clearCurrentChat();
      onClose();
    } catch (e) {
      toast.error(e.message);
    }
  }

  async function doTransfer(userId, name) {
    if (transferBusy || !confirm(tr("Передать владение каналом пользователю {}?", name))) return;
    setTransferBusy(true);
    try {
      await transferChannelOwnership(groupId, userId);
      await loadMembers();
      await refreshChats();
      toast.success(tr("Владение передано"));
    } catch (e) { toast.error(e.message); }
    finally { setTransferBusy(false); }
  }

  const safeMembers = Array.isArray(members) ? members : [];
  const safeContacts = Array.isArray(contacts) ? contacts : [];
  const myMember = safeMembers.find((m) => getUserId(m) === me?.id);
  const isAdmin = myMember?.role === 'admin';
  const memberIds = new Set(safeMembers.map((m) => getUserId(m)));
  const available = safeContacts.filter((c) => !memberIds.has(getUserId(c)));

  return (
    <div
      className={styles.overlay}
      onClick={(e) => e.target === e.currentTarget && onClose()}
    >
      <div ref={modalRef} className={styles.modal} role="dialog" aria-modal="true" aria-label={currentChat?.name || tr("Группа")}>
        <div className={styles.header}>
          <span className={styles.title}>{currentChat?.name || tr("Группа")}</span>
          <button className={styles.closeBtn} onClick={onClose} aria-label={tr("Закрыть")}>
            ✕
          </button>
        </div>

        {currentChat?.channel && <div className={styles.channelMeta}>
          {groupKind(currentChat.channel,true)}
          {currentChat.channel.description && <p>{currentChat.channel.description}</p>}
        </div>}
        <div className={styles.groupPhoto}>
          <div className={styles.avatar}><Avatar path={currentChat?.avatar_url}>{groupIcon(currentChat?.channel)}</Avatar></div>
          {isAdmin && <label>
            {currentChat?.avatar_url ? tr("Сменить фото группы") : tr("Добавить фото группы")}
            <input type="file" accept={IMAGE_ACCEPT} hidden onChange={uploadPhoto} />
          </label>}
          {isAdmin && currentChat?.avatar_url && (
            <button type="button" className={styles.removeBtn} onClick={deletePhoto} title={tr("Удалить фото группы")}>✕</button>
          )}
        </div>
        <div className={styles.sectionTitle}>
          {tr("Участники (")}{safeMembers.length})
        </div>
        <div className={styles.memberList}>
          {safeMembers.map((m) => {
            const uId = getUserId(m);
            const uName = getName(m);
            return (
              <div key={uId} className={styles.member}>
                <div className={styles.avatar}><Avatar path={m.avatar_url}>{initials(uName)}</Avatar></div>
                <span className={styles.memberName}>
                  {uName}
                  {m.role === 'admin' && (
                    <span className={styles.adminBadge}>admin</span>
                  )}
                </span>
                {uId === me?.id ? (
                  <span className={styles.youLabel}>{tr("вы")}</span>
                ) : (
                  isAdmin && (
                    <>
                      {currentChat?.channel && <button type="button" className={styles.transferBtn}
                        disabled={transferBusy} onClick={() => doTransfer(uId, uName)} title={tr("Передать владение")}>{tr("Передать владение")}</button>}
                      <button className={styles.removeBtn} onClick={() => doRemove(uId, uName)}>✕</button>
                    </>
                  )
                )}
              </div>
            );
          })}
        </div>

        {isAdmin && available.length > 0 && (
          <>
            <div className={styles.sectionTitle}>{tr("Добавить из контактов")}</div>
            <div className={styles.pickerList}>
              {available.map((c) => {
                const uName = getName(c);
                return (
                  <button
                    key={getUserId(c)}
                    className={styles.pickerItem}
                    onClick={() => doInvite(c)}
                  >
                    <div className={styles.avatar}><Avatar path={c.avatar_url}>{initials(uName)}</Avatar></div>
                    <span className={styles.pickerName}>{uName}</span>
                    <span className={styles.addLabel}>{tr("+ добавить")}</span>
                  </button>
                );
              })}
            </div>
          </>
        )}

        <div className={styles.footerActions}>
          {!isAdmin && <button className={styles.leaveBtn} onClick={doLeave}>
            {tr(currentChat?.channel ? "Покинуть канал" : "Покинуть группу")}
          </button>}
          {isAdmin && (
            <button className={styles.deleteBtn} onClick={doDelete}>
              {tr("🗑 Удалить")}
            </button>
          )}
        </div>
      </div>
    </div>
  );
}
