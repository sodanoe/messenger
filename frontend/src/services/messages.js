import { api } from './api';
import { tr } from '../i18n';
import { messagePermalink } from '../utils/messagePermalink';
import toast from 'react-hot-toast';
import useAppStore from '../store/useAppStore';

// Direct chats, groups and channels use the same timeline and ACL.
export function getTimeline(chatId, cursor = null, signal = undefined) {
  const query = cursor == null ? 'scope=timeline&mark_read=false' : 'scope=timeline&cursor=' + cursor;
  return api(`/chats/${chatId}/messages?${query}`, 'GET', null, true, signal);
}

export function locateMessage(chatId, messageId, signal) {
  return api(`/chats/${chatId}/messages/${messageId}/location`, 'GET', null, true, signal);
}

export async function copyMessageLink(chatId, messageId) {
  const link = messagePermalink(chatId, messageId);
  try {
    await navigator.clipboard.writeText(link);
    toast.success(tr("Ссылка скопирована"));
  } catch {
    // Older/non-secure browsers can still copy the selected text manually.
    window.prompt(tr("Ссылка на сообщение"), link);
  }
}

export function deleteMessage(chatId, messageId) {
  return api(`/chats/${chatId}/messages/${messageId}`, 'DELETE');
}

export function markChatRead(chatId, messageId, marker = null) {
  return api(`/chats/${chatId}/read`, 'POST', {message_id:messageId, manual_unread_token:marker});
}

export async function editMessageContent(chatId, messageId, content, expectedContent) {
  if (!content.trim()) throw new Error(tr('Введите текст сообщения'));
  if ([...content].length > 32768) throw new Error(tr('В сообщении больше 32 768 символов'));
  await api(`/chats/${chatId}/messages/${messageId}`, 'PUT', {new_content:content, expected_content:expectedContent});
  return content;
}

// Event-only DOM access, not part of rendering menu descriptions.
export function focusReplyComposer() {
  useAppStore.getState().inputRef?.current?.focus();
}
