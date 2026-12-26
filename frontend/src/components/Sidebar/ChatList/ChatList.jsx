import { useEffect, useState } from 'react';
import { tr } from '../../../i18n';
import toast from 'react-hot-toast';
import ActionMenu from '../../ActionMenu/ActionMenu';
import { isTouchLayout } from '../../../utils/viewport';
import { closeDirectConversation, markUnreadAndClose, setChatFavorite } from '../../../services/chats';
import { setChatNotifications } from '../../../services/notificationPreferences';
import useAppStore from '../../../store/useAppStore';
import { partitionConversations } from '../../../utils/chatListFilters';
import { chatMuted } from '../../../utils/notificationPreferences';
import ChatListItem from './ChatListItem/ChatListItem';
import styles from './ChatList.module.css';

export default function ChatList({ chats, filter = "all" }) {
  const [menu,setMenu] = useState(null);
  const [pending,setPending] = useState(null);
  const currentChat = useAppStore(s => s.currentChat);
  const me = useAppStore(s => s.me);
  const { setCurrentChat } = useAppStore.getState();

  const { favorites, active, archived } = partitionConversations(chats, filter);

  const menuChat = menu?.opener?.isConnected && [...favorites,...active,...archived].find(chat=>chat.id === menu.id);
  useEffect(()=>{
    if (!menu) return;
    const dismiss = ()=>setMenu(null);
    window.addEventListener('resize',dismiss);
    return ()=>window.removeEventListener('resize',dismiss);
  },[menu]);

  function openActions(event, chat) {
    const opener = event.currentTarget;
    if (menu?.id === chat.id && menuChat) {setMenu(null);return;}
    const rect = opener.getBoundingClientRect();
    const viewport = window.visualViewport;
    const bottom = (viewport?.offsetTop || 0) + (viewport?.height || window.innerHeight);
    setMenu({id:chat.id, opener, compact:isTouchLayout(),
      position:{left:Math.max(8,Math.min(rect.right-220,window.innerWidth-228)),
        top:Math.max(8,Math.min(rect.bottom,bottom-184))}});
  }

  async function runAction(chat, action) {
    if (pending) return;
    setPending(chat.id);
    try {
      if (action === 'hide') {
        if (await closeDirectConversation(chat.id)) toast.success(tr("Диалог закрыт только у вас. История сохранена."));
      } else if (action === 'favorite') {
        await setChatFavorite(chat.id,!chat.favorite);
      } else if (action === 'mute') {
        const data = await setChatNotifications(chat.id,!chatMuted(me,chat));
        if (data) toast.success(tr(data.notifications_muted ? "Уведомления отключены" : "Уведомления включены"));
      } else if (action === 'unread') {
        if (await markUnreadAndClose(chat.id)) toast.success(tr("Чат отмечен непрочитанным"));
      }
    } catch (error) {toast.error(error.message);}
    finally {setPending(null);}
  }

  function actionsFor(chat) {
    const muted = chatMuted(me,chat);
    const entries = [
      {key:'favorite',label:tr(chat.favorite ? 'Убрать из избранного' : 'Добавить в избранное'),icon:chat.favorite?'★':'☆'},
      {key:'mute',label:tr(muted ? 'Включить уведомления чата' : 'Отключить уведомления чата'),icon:muted?'🔔':'🔕'},
    ];
    if (chat.last_message_id) entries.push({key:'unread',label:tr('Отметить непрочитанным'),icon:'✉'});
    if (chat.type === 'direct') entries.push({key:'hide',label:tr('Закрыть диалог'),icon:'×'});
    return entries.map(item=>({...item, disabled:pending != null, run:()=>runAction(chat,item.key)}));
  }

  if (!favorites.length && !active.length && !archived.length) {
    return (
      <div className={styles.list}>
        <div className={styles.empty}>
          {filter === "all" ? <>{tr("Чатов пока нет.")}<br />{tr("Найди кого-нибудь через поиск.")}</> : tr("Нет чатов по выбранному фильтру")}
        </div>
      </div>
    );
  }

  function renderChat(chat) {
    return (
      <ChatListItem
          key={`${chat.type}-${chat.id}`}
          id={chat.id}
          type={chat.type}
          channel={chat.channel}
          archived={chat.archived}
          name={chat.name || (chat.type === 'group' ? tr("Безымянная группа") : tr("Пользователь"))}
          isOnline={chat.is_online}
          hasUnread={chat.has_unread}
          muted={chatMuted(me,chat)}
          inactive={chat.peer_active === false}
          isActive={current_chat_is_active(currentChat, chat)}
          avatarUrl={chat.avatar_url}
          onClick={() => setCurrentChat(chat)}
          onActions={event=>openActions(event,chat)}
          actionsOpen={Boolean(menuChat && menuChat.id===chat.id)}
        />
    );
  }

  const sections = [
    { label: tr("Каналы"), chats: active.filter(chat => chat.channel) },
    { label: tr("Группы"), chats: active.filter(chat => chat.type === 'group' && !chat.channel) },
    { label: tr("Личные диалоги"), chats: active.filter(chat => chat.type === 'direct') },
  ];
  return <div className={styles.list} onScroll={()=>setMenu(null)}>
    {favorites.length > 0 && <section className={styles.section} aria-label={tr("Избранное")}>
      <h3>{tr("Избранное")}</h3>
      {favorites.map(renderChat)}
    </section>}
    {sections.filter(section => section.chats.length).map(section =>
      <section key={section.label} className={styles.section} aria-label={section.label}>
        <h3>{section.label}</h3>
        {section.chats.map(renderChat)}
      </section>
    )}
    {archived.length > 0 && <section className={styles.section} aria-label={tr("Архив")}>
      <h3>{tr("Архив")}</h3>
      {archived.map(renderChat)}
    </section>}
    {menuChat && <ActionMenu key={menuChat.id} title={tr("Действия чата: {}",menuChat.name || tr("Пользователь"))} actions={actionsFor(menuChat)}
      compact={menu.compact} position={menu.position} onClose={()=>setMenu(null)} restoreFocusOnAction />}
  </div>;
}

function current_chat_is_active(current, chat) {
  return current?.id === chat.id && current?.type === chat.type;
}