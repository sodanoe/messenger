import { tr } from '../../../i18n';
import { useCallback, useEffect, useRef, useState } from 'react';
import useAppStore from '../../../store/useAppStore';
import {
  getGroupMembers,
  inviteMember,
  removeMember,
  leaveGroup,
  deleteGroup,
  setGroupMemberRole,
  renameGroup,
  setGroupArchived,
} from '../../../services/groups';
import { checkUploadPolicy, api, IMAGE_ACCEPT } from '../../../services/api';
import { leaveChannel, transferChannelOwnership, updateChannel } from '../../../services/channels';
import ChannelPostingSettings from './ChannelPostingSettings';
import MemberInvitePanel from './MemberInvitePanel';
import ConversationMetadataForm from './ConversationMetadataForm';
import { Avatar } from '../../PrivateImage';
import { initials } from '../../../utils/format';
import { groupIcon, groupKind } from '../../../utils/chatPresentation';
import toast from 'react-hot-toast';
import styles from './GroupInfoModal.module.css';

export default function GroupInfoModal({ onClose }) {
  const currentChat = useAppStore(s => s.currentChat);
  const me = useAppStore(s => s.me);
  const { setChats, clearCurrentChat } = useAppStore.getState();
  const modalRef=useRef(null);
  const [members, setMembers] = useState([]);
  const [transferBusy, setTransferBusy] = useState(false);
  const [archiveBusy, setArchiveBusy] = useState(false);
  const archived = Boolean(currentChat?.archived);
  const [editing, setEditing] = useState(false);
  const [roleBusy, setRoleBusy] = useState(false);
  const membersRequest = useRef(null);
  const membershipRevision = useAppStore(s => s.membershipRevision);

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

  const loadMembers = useCallback(async () => {
    membersRequest.current?.abort();
    const controller = new AbortController();
    membersRequest.current = controller;
    try {
      const data = await getGroupMembers(groupId, controller.signal);
      if (!controller.signal.aborted) setMembers(data.members);
    } catch (error) {
      if (!controller.signal.aborted) toast.error(error.message);
    }
  }, [groupId]);

  useEffect(() => {
    if (!groupId) return;
    let cancelled = false;
    queueMicrotask(() => { if (!cancelled) loadMembers(); });
    return () => { cancelled = true; membersRequest.current?.abort(); };
  }, [groupId, loadMembers, membershipRevision]);

  async function refreshChats() {
    try {
      const data = await api('/chats/', 'GET');
      if (data?.chats) setChats(data.chats);
    } catch (error) { toast.error(error.message); }
  }

  async function saveMetadata(name, description) {
    if (currentChat?.channel) await updateChannel(groupId, {name, description});
    else await renameGroup(groupId, name);
    await refreshChats();
    setEditing(false);
    toast.success(tr("Сохранено"));
  }

  async function doArchive() {
    if (archiveBusy || !confirm(tr(archived ? 'Восстановить чат из архива?' : 'Архивировать чат? История сохранится, отправка будет отключена.'))) return;
    setArchiveBusy(true);
    try {
      await setGroupArchived(groupId, !archived);
      setEditing(false);
      await refreshChats();
      toast.success(tr(archived ? 'Чат восстановлен' : 'Чат архивирован'));
    } catch (error) { toast.error(error.message); }
    finally { setArchiveBusy(false); }
  }

  async function uploadPhoto(event) {
    const file = event.target.files?.[0];
    event.target.value = '';
    if (!file) return;
    const {sessionVersion} = useAppStore.getState();
    const body = new FormData();
    body.append('file', file);
    try {
      await checkUploadPolicy(file);
      if (useAppStore.getState().sessionVersion !== sessionVersion) return;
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

  async function doInvite(userId) {
    await inviteMember(groupId, userId);
    toast.success(tr("Добавлен"));
    await loadMembers();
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

  async function doSetRole(member) {
    if (roleBusy) return;
    const promote = member.role !== 'admin';
    const name = member.username || tr('Неизвестный');
    if (!confirm(tr(promote ? 'Назначить {} администратором?' : 'Снять права администратора у {}?', name))) return;
    setRoleBusy(true);
    try {
      await setGroupMemberRole(groupId, member.id, promote ? 'admin' : 'member');
      toast.success(tr(promote ? 'Администратор назначен' : 'Права администратора сняты'));
      await loadMembers();
    } catch (error) {
      toast.error(error.message);
    } finally { setRoleBusy(false); }
  }

  const safeMembers = Array.isArray(members) ? members : [];
  const myMember = safeMembers.find((m) => m.id === me?.id);
  const isAdmin = myMember?.role === 'admin';
  const legacyGroup = !currentChat?.channel;
  const adminCount = safeMembers.filter(member => member.role === 'admin' && member.is_active !== false).length;
  const canLeave = Boolean(myMember) && (!isAdmin || (legacyGroup && adminCount > 1));
  const memberIds = new Set(safeMembers.map((m) => m.id));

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
          {currentChat.channel.posting_policy === "news" && <p>{tr("Новостной канал")}</p>}
        </div>}
        {currentChat?.channel && isAdmin && !archived && <ChannelPostingSettings
          key={JSON.stringify([groupId, currentChat.channel.posting_policy, members.map(m => [m.id, Boolean(m.channel_author), m.role, m.is_active])])}
          chat={currentChat} members={members} refresh={async () => { await loadMembers(); await refreshChats(); }} />}
        {archived && <p className={styles.adminHint}>{tr("Чат архивирован. Доступно только чтение.")}</p>}
        {isAdmin && !archived && (editing
          ? <ConversationMetadataForm key={groupId} chat={currentChat} onSave={saveMetadata} onCancel={() => setEditing(false)}/>
          : <button type="button" className={styles.editMetadata} onClick={() => setEditing(true)}>
              {tr(currentChat?.channel ? "Редактировать канал" : "Переименовать группу")}
            </button>)}
        <div className={styles.groupPhoto}>
          <div className={styles.avatar}><Avatar path={currentChat?.avatar_url}>{groupIcon(currentChat?.channel)}</Avatar></div>
          {isAdmin && !archived && <label>
            {currentChat?.avatar_url ? tr("Сменить фото группы") : tr("Добавить фото группы")}
            <input type="file" accept={IMAGE_ACCEPT} hidden onChange={uploadPhoto} />
          </label>}
          {isAdmin && !archived && currentChat?.avatar_url && (
            <button type="button" className={styles.removeBtn} onClick={deletePhoto} title={tr("Удалить фото группы")}>✕</button>
          )}
        </div>
        <div className={styles.footerActions}>
          {isAdmin && legacyGroup && adminCount === 1 && <p className={styles.adminHint}>{tr("Назначьте другого администратора, чтобы покинуть группу.")}</p>}
          {canLeave && <button className={styles.leaveBtn} onClick={doLeave}>
            {tr(currentChat?.channel ? "Покинуть канал" : "Покинуть группу")}
          </button>}
          {isAdmin && <button type="button" className={styles.archiveBtn} disabled={archiveBusy} onClick={doArchive}>
            {tr(archived ? 'Восстановить из архива' : 'Архивировать чат')}
          </button>}
          {isAdmin && !archived && (
            <button type="button" className={styles.deleteBtn} onClick={doDelete}>
              {tr(currentChat?.channel ? "Удалить канал" : "Удалить группу")}
            </button>
          )}
        </div>
        <div className={styles.sectionTitle}>
          {tr("Участники (")}{safeMembers.length})
        </div>
        <div className={styles.memberList}>
          {safeMembers.map((m) => {
            const uId = m.id;
            const uName = m.username || tr("Юзер #{}", m.id);
            return (
              <div key={uId} className={styles.member}>
                <div className={styles.avatar}><Avatar path={m.avatar_url}>{initials(uName)}</Avatar></div>
                <span className={styles.memberName}>
                  {uName}
                  {m.is_bot && <span className={styles.adminBadge}>{tr('Бот')}</span>}
                  {m.is_active === false && <span className={styles.inactiveBadge}>{tr("Деактивирован")}</span>}
                  {m.role === 'admin' && (
                    <span className={styles.adminBadge}>{tr("Админ")}</span>
                  )}
                </span>
                {uId === me?.id && <span className={styles.youLabel}>{tr("вы")}</span>}
                {isAdmin && !m.is_bot && legacyGroup && (m.role === 'admin' ? m.is_active === false || adminCount > 1 : m.is_active !== false) &&
                  <button type="button" className={styles.roleBtn} disabled={roleBusy}
                    title={tr(m.role === 'admin' ? "Снять права администратора" : "Назначить администратором")}
                    aria-label={tr(m.role === 'admin' ? "Снять права администратора у {}" : "Назначить администратором {}", uName)}
                    onClick={() => doSetRole(m)}>
                    {tr(m.role === 'admin' ? "Снять" : "Админ")}
                  </button>}
                {isAdmin && uId !== me?.id && <>
                  {currentChat?.channel && !m.is_bot && m.is_active !== false && <button type="button" className={styles.transferBtn}
                    disabled={transferBusy} onClick={() => doTransfer(uId, uName)} title={tr("Передать владение")}>{tr("Передать владение")}</button>}
                  {m.role !== 'admin' && <button type="button" className={styles.removeBtn}
                    aria-label={tr("Удалить {} из группы", uName)} onClick={() => doRemove(uId, uName)}>✕</button>}
                </>}
              </div>
            );
          })}
        </div>

        {isAdmin && !archived && <MemberInvitePanel memberIds={memberIds} onInvite={doInvite} />}
      </div>
    </div>
  );
}
