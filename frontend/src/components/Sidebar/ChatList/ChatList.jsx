import { tr } from '../../../i18n';
import useAppStore from '../../../store/useAppStore';
import ChatListItem from './ChatListItem/ChatListItem';
import styles from './ChatList.module.css';

export default function ChatList({ chats }) {
  const currentChat = useAppStore(s => s.currentChat);
  const { setCurrentChat } = useAppStore.getState();

  const items = Array.isArray(chats) ? chats.filter(chat => !chat.hidden) : [];

  if (items.length === 0) {
    return (
      <div className={styles.list}>
        <div className={styles.empty}>
          {tr("Чатов пока нет.")}<br />{tr("Найди кого-нибудь через поиск.")}
        </div>
      </div>
    );
  }

  return (
    <div className={styles.list}>
      {items.map((chat) => (
        <ChatListItem
          key={`${chat.type}-${chat.id}`}
          type={chat.type}
          channel={chat.channel}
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
      ))}
    </div>
  );
}

function current_chat_is_active(current, chat) {
  return current?.id === chat.id && current?.type === chat.type;
}