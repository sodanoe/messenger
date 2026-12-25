import { useState } from 'react';
import { usePagedApiList } from './usePagedApiList';

export function useWebhookChatPicker(botId) {
  const [query, setQuery] = useState('');
  const [chatId, setChatId] = useState('');
  const choices = usePagedApiList(`/admin/bots/${botId}/webhook-chats?limit=30&q=${encodeURIComponent(query.trim())}`, 'chats');
  const available = choices.page?.chats ?? [];
  const validChat = available.some(chat => String(chat.id) === chatId);

  function changeQuery(value) {
    setQuery(value);
    setChatId('');
  }

  return {...choices, query, changeQuery, chatId, setChatId, available, validChat};
}
