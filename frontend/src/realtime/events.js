import { tr } from '../i18n';
import { fetchMe } from '../services/auth';
import { shouldNotify } from '../utils/notificationPreferences';
import useAppStore from '../store/useAppStore';
import toast from 'react-hot-toast';

export function receive(msg, sync, notifyUser) {
  const store = useAppStore.getState();
  const chat = store.currentChat;
  const myId = store.me?.id;

  if (msg.type === 'resync_required') {
    sync.refresh();
    return;
  }
  if (msg.type === 'chat_categories_updated') {
    if (msg.user_id === myId && typeof window.dispatchEvent==='function') window.dispatchEvent(new Event('msng:chat-categories-updated'));
    return;
  }
  if (msg.type === 'totp_security_updated') {
    if (msg.user_id === myId) window.dispatchEvent(new Event('msng:totp-security-updated'));
    return;
  }
  if (['password_recovery_requested','password_recovery_used','password_recovery_cancelled'].includes(msg.type)) {
    if (msg.user_id === myId) {
      if (msg.type === 'password_recovery_requested') toast.error(tr("Владелец сервера выдал код восстановления вашего пароля. Проверьте профиль."));
      if (msg.type === 'password_recovery_used') toast.error(tr("Код восстановления вашего пароля использован. Прежние сеансы завершаются."));
      if (msg.type !== 'password_recovery_used') {
        const session = store.sessionVersion;
        fetchMe().then(profile => {
          const live = useAppStore.getState();
          if (live.sessionVersion === session && live.me?.id === myId) live.setMe(profile);
        }).catch(() => {});
      }
    }
    return;
  }
  if (msg.type === 'account_role_updated') {
    if (msg.user_id === myId) {
      const session = store.sessionVersion;
      fetchMe().then(profile => {
        const live = useAppStore.getState();
        if (live.sessionVersion === session && live.me?.id === myId) live.setMe(profile);
      }).catch(() => {});
    }
    return;
  }
  if (msg.type === 'appearance_preferences_updated') {
    if (msg.user_id === myId) sync.reloadAppearancePreference();
    return;
  }
  if (msg.type === 'notification_preferences_updated') {
    if (msg.user_id === myId) sync.reloadNotificationPreferences();
    return;
  }
  if (msg.type === 'chat_notification_updated') {
    sync.reloadChats();
    return;
  }
  if (msg.type === 'pins_updated') {
    if (msg.chat_id === chat?.id) store.refreshPins();
    return;
  }
  if (msg.type === 'saved_messages_updated') {
    store.refreshSavedInbox();
    return;
  }
  if (msg.type === 'thread_follow_updated') {
    store.refreshThreadInbox();
    store.refreshMentions();
    if (msg.chat_id === chat?.id) store.refreshThreads(msg.root_id);
    return;
  }
  if (msg.type === 'thread_updated') {
    store.refreshThreadInbox();
    if (msg.chat_id === chat?.id) store.updateThreadCount(msg.root_id, msg.reply_count, msg.change_version);
    return;
  }
  if (msg.type === 'messages_read') {
    store.recordPeerRead(msg.chat_id, msg.message_id);
    return;
  }
  if (msg.type === 'chat_read') {
    store.markRead(msg.chat_id, msg.message_id);
    store.refreshMentions();
    return;
  }

  // Сервер использует new_message и для диалогов, и для групп.
  if (msg.type === 'new_message' || msg.type === 'new_group_message') {
    if (msg.replay && store.syncCursor != null) return;
    const chatId = msg.chat_id;
    const target = store.chats.find(c => c.id === chatId);
    const mentioned = msg.group_mentioned === true || msg.mentions?.some(item => item.user_id === myId);
    if (mentioned) store.refreshMentions();
    if (chat?.id === chatId && store.deletedIds.has(msg.id)) return;
    const newer = !(target?.last_message_id >= msg.id);
    const separateTimeline = target && "last_timeline_incoming_id" in target;
    const newTimelineIncoming = msg.thread_root_id == null && msg.sender_id !== myId &&
      msg.id > (target?.last_timeline_incoming_id || 0);
    const incoming = (newer || (separateTimeline && newTimelineIncoming)) && msg.sender_id !== myId && !msg.replay &&
      !(store.readThrough[chatId] >= msg.id);
    if (chat?.id === chatId) {
      store.addMessage({ ...msg, content: msg.content || '', reactions: msg.reactions || [] });
      // Replies have their own personal unread state on the new API.
      if (store.adminWorkspaceOpen && incoming && (msg.thread_root_id == null || !separateTimeline)) store.setChatUnread(chatId, true);
      if (!separateTimeline && msg.thread_root_id != null && msg.sender_id !== myId && !(store.readThrough[chatId] >= msg.id)) {
        store.setChatUnread(chatId, true);
      }
    } else if (incoming) {
      if (msg.thread_root_id == null || !separateTimeline) store.setChatUnread(chatId, true);
    }
    const eligible = !msg.group_mention || (target && mentioned);
    if (incoming && eligible && (chat?.id !== chatId || document.hidden || store.adminWorkspaceOpen) && shouldNotify(store.me,target ?? {id:chatId},mentioned)) {
      notifyUser(mentioned ? tr("Вас упомянули в {}", target?.name || tr("Чат")) : target?.name || tr("Новое сообщение"), msg.content || '', {chatId,messageId:msg.id});
    }
    if (!msg.replay && (newer || (separateTimeline && newTimelineIncoming))) {
      store.updateChatLastMessage(chatId, msg.content || (msg.attachment ? "📎 " + msg.attachment.name : tr("🖼 Фотография")), msg.created_at, msg.id, msg.sender_id, msg.thread_root_id);
    }
    if ((!target || target.hidden) && !msg.replay) sync.reloadChats();
  }

  // ── Реакции ──────────────────────────────────────────
  if (msg.type === 'reaction_update' || msg.type === 'group_reaction_update') {
    if (msg.chat_id === chat?.id) store.updateMessageReactions(msg.message_id, msg.reactions, msg.change_version);
  }

  // ── Удаление сообщения ───────────────────────────────
  if (msg.type === 'message_deleted' || msg.type === 'group_message_deleted') {
    if (msg.chat_id === chat?.id) store.refreshPins();
    store.refreshSavedInbox();
    store.refreshThreadInbox();
    store.refreshMentions();
    if (msg.chat_id === chat?.id) store.removeMessage(msg.message_id);
    sync.reloadChats();
  }

  if (msg.type === 'message_edited') {
    if (msg.chat_id === chat?.id) store.refreshPins();
    store.refreshSavedInbox();
    store.refreshThreadInbox();
    if (msg.chat_id === chat?.id) store.editMessage(msg.message_id, msg.content, msg.change_version, msg.mentions, msg.group_mention, msg);
    if (Array.isArray(msg.mentions)) store.refreshMentions();
    const target = store.chats.find(c => c.id === msg.chat_id);
    if ((msg.chat_id !== chat?.id || document.hidden || store.adminWorkspaceOpen) && msg.new_mention_user_ids?.includes(myId) &&
        shouldNotify(store.me,target ?? {id:msg.chat_id},true)) {
      notifyUser(tr('Вас упомянули в {}', target?.name || tr('Чат')), msg.content || '', {chatId:msg.chat_id,messageId:msg.message_id});
    }
    sync.reloadChats();
  }

  if (msg.type === 'contact_updated') {
    store.clearLastSeen(msg.user_id);
    store.refreshContacts();
    sync.reloadChats();
  }

  if (msg.type === 'presence_privacy_updated') {
    store.clearLastSeen(msg.user_id);
    if (msg.user_id === myId) {
      const session = store.sessionVersion;
      fetchMe().then(profile => {
        const state = useAppStore.getState();
        if (state.sessionVersion === session && state.me?.id === myId) state.setMe({...state.me, show_last_seen: profile.show_last_seen});
      }).catch(() => {});
    } else {
      sync.reloadChats();
    }
    return;
  }

  if (msg.type === 'profile_updated' || msg.type === 'chat_updated') {
    if (msg.type === 'chat_updated' && msg.chat_id === chat?.id) store.refreshPins();
    store.refreshThreadInbox();
    if (chat?.type === 'group' && (msg.type === 'profile_updated' || chat.id === msg.chat_id)) store.refreshMembers();
    if (msg.type === 'profile_updated') store.refreshContacts();
    sync.reloadChats();
  }

  // ── Удаление группы (для всех участников) ────────────
  if (msg.type === 'chat_deleted') {
    if(typeof window.dispatchEvent==='function')window.dispatchEvent(new Event('msng:chat-categories-updated'));
    store.refreshSavedInbox();
    store.refreshThreadInbox();
    store.refreshMentions();
    const targetChat = store.chats.find(c => c.id === msg.chat_id);
    if (targetChat?.type === 'group') {
      toast(tr("Группа «{}» удалена", targetChat.name));
    }
    sync.invalidateList();
    store.setChats(store.chats.filter(c => c.id !== msg.chat_id));
    if (chat?.id === msg.chat_id) {
      store.clearCurrentChat();
    }
  }

  // ── Тебя удалили из группы ───────────────────────────
  if (msg.type === 'member_removed') {
    if(typeof window.dispatchEvent==='function')window.dispatchEvent(new Event('msng:chat-categories-updated'));
    store.refreshSavedInbox();
    store.refreshThreadInbox();
    store.refreshMentions();
    const targetChat = store.chats.find(c => c.id === msg.chat_id);
    const name = msg.chat_name || targetChat?.name || tr("Группа");
    toast(tr("Вас удалили из группы «{}»", name));
    sync.invalidateList();
    store.setChats(store.chats.filter(c => c.id !== msg.chat_id));
    if (chat?.id === msg.chat_id) {
      store.clearCurrentChat();
    }
  }

  // ── Тебя добавили в группу ───────────────────────────
  if (msg.type === 'group_member_added') {
    if(typeof window.dispatchEvent==='function')window.dispatchEvent(new Event('msng:chat-categories-updated'));
    const name = msg.chat_name || tr("Группа");
    toast.success(tr("Вас добавили в группу «{}»", name));
    // Обновляем список чатов чтобы новая группа появилась
    sync.reloadChats();
  }

  // ── Онлайн статус ────────────────────────────────────
  if (msg.type === 'contacts_online') store.setOnlineContacts(msg.user_ids || []);
  if (msg.type === 'user_online') store.updateChatOnline(msg.user_id, true);
  if (msg.type === 'user_offline') {
    store.updateChatOnline(msg.user_id, false);
    store.clearLastSeen(msg.user_id);
    if (store.chats.some(c => c.type === 'direct' && c.other_user_id === msg.user_id)) sync.reloadChats();
  }
}
