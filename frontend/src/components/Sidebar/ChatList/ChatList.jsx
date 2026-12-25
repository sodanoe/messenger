import { tr } from '../../../i18n';
import useAppStore from '../../../store/useAppStore';
import { useInterfaceStyle } from '../../../store/interfaceStyle';
import ChatListItem from './ChatListItem/ChatListItem';
import styles from './ChatList.module.css';

export default function ChatList({ chats }) {
  const currentChat = useAppStore(s => s.currentChat);
  const workspace = useInterfaceStyle(s => s.mode === "workspace");
  const { setCurrentChat } = useAppStore.getState();

  const items = Array.isArray(chats) ? chats.filter(chat => !chat.hidden) : [];

  const archived = items.filter(chat => chat.archived);
  const active = items.filter(chat => !chat.archived);

  if (items.length === 0) {
    return (
      <div className={styles.list}>
        <div className={styles.empty}>
          {tr("Чатов пока нет.")}<br />{tr("Найди кого-нибудь через поиск.")}
        </div>
      </div>
    );
  }

  function renderChat(chat) {
    return (
      <ChatListItem
          key={`${chat.type}-${chat.id}`}
          type={chat.type}
          channel={chat.channel}
          archived={chat.archived}
          id={chat.id}
          name={chat.name || (chat.type === 'group' ? tr("Безымянная группа") : tr("Пользователь"))}
          isOnline={chat.is_online}
          lastMessage={chat.last_message}
          hasUnread={chat.has_unread}
          time={chat.updated_at}
          mediaId={chat.last_msg_media_id}
          fileName={chat.last_msg_file_name}
          isActive={current_chat_is_active(currentChat, chat)}
          avatarUrl={chat.avatar_url}
          onClick={() => setCurrentChat(chat)}
        />
    );
  }

  const sections = [
    { label: tr("Каналы"), chats: active.filter(chat => chat.channel) },
    { label: tr("Группы"), chats: active.filter(chat => chat.type === 'group' && !chat.channel) },
    { label: tr("Личные диалоги"), chats: active.filter(chat => chat.type === 'direct') },
  ];
  return <div className={styles.list}>
    {workspace ? sections.filter(section => section.chats.length).map(section =>
      <section key={section.label} className={styles.section} aria-label={section.label}>
        <h3>{section.label}</h3>
        {section.chats.map(renderChat)}
      </section>
    ) : active.map(renderChat)}
    {archived.length > 0 && <section className={styles.section} aria-label={tr("Архив")}>
      <h3>{tr("Архив")}</h3>
      {archived.map(renderChat)}
    </section>}
  </div>;
}

function current_chat_is_active(current, chat) {
  return current?.id === chat.id && current?.type === chat.type;
}