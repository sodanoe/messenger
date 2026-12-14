export function handleNewMessage(msg, store, notifyUser) {
  const isLegacyGroupEvent = msg.type === 'new_group_message';
  if (msg.type !== 'new_message' && !isLegacyGroupEvent) return;

  const chat = store.currentChat;
  const chatId = msg.chat_id;
  const isOpen = chat && chat.id === chatId && (!isLegacyGroupEvent || chat.type === 'group');

  if (msg.sender_id !== store.me?.id) {
    if (isOpen) {
      store.addMessage({
        id: msg.id,
        content: msg.content || '',
        content_encrypted: null,
        sender_id: msg.sender_id,
        sender_username: msg.sender_username || null,
        created_at: msg.created_at,
        media_url: msg.media_url || null,
        reply_to: msg.reply_to || null,
        reactions: [],
      });
    } else {
      store.setChatUnread(chatId, true);
      const targetChat = store.chats.find(c => c.id === chatId);
      const title = isLegacyGroupEvent
        ? `# ${targetChat?.name || 'Группа'}`
        : targetChat?.name || 'Новое сообщение';
      notifyUser(title, msg.content || '');
    }
  }

  store.updateChatLastMessage(chatId, msg.content || 'Файл', msg.created_at);
}
