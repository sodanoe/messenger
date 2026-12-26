import { api } from './api';
import useAppStore from '../store/useAppStore';

export async function setDirectChatHidden(chatId, hidden) {
  const { sessionVersion } = useAppStore.getState();
  await api(`/chats/${chatId}/visibility`, 'PATCH', { hidden });
  // Read committed visibility: a message might have arrived while closing.
  // Never overwrite a newer message observed by the live connection.
  const data = await api('/chats/').catch(() => null);
  const state = useAppStore.getState();
  if (state.sessionVersion !== sessionVersion) return;
  const fresh = data?.chats.find(chat => chat.id === chatId);
  if (data && !fresh) return;
  const update = chat => chat?.id === chatId && (!fresh || !((chat.last_message_id ?? 0) > (fresh.last_message_id ?? 0)))
    ? { ...chat, hidden: fresh?.hidden ?? hidden }
    : chat;
  useAppStore.setState({
    chats: state.chats.map(update),
    currentChat: update(state.currentChat),
  });
}

export async function setChatFavorite(chatId, favorite) {
  const { sessionVersion } = useAppStore.getState();
  await api('/chats/' + chatId + '/favorite', 'PATCH', { favorite });
  const data = await api('/chats/').catch(() => null);
  const state = useAppStore.getState();
  if (state.sessionVersion !== sessionVersion) return;
  const fresh = data?.chats.find(chat => chat.id === chatId);
  if (data && !fresh) return;
  const update = chat => chat?.id === chatId ? { ...chat, favorite: fresh?.favorite ?? favorite } : chat;
  useAppStore.setState({
    chats: state.chats.map(update),
    currentChat: update(state.currentChat),
  });
}

export async function markConversationUnread(chatId) {
  const { sessionVersion, chats } = useAppStore.getState();
  const previous = chats.find(c => c.id === chatId)?.manual_unread_token ?? null;
  const result = await api('/chats/' + chatId + '/unread', 'PATCH', { unread: true });
  const state = useAppStore.getState();
  if (state.sessionVersion === sessionVersion) state.setManualUnreadToken(chatId, result.manual_unread_token, previous);
}

// Keep navigation behavior identical for the header and sidebar actions.
// A request for another row, or an account/chat switch while it is in flight,
// must not close the newly selected chat.
async function closeSelectedAfter(chatId, change) {
  const {sessionVersion, chatVersion, currentChat} = useAppStore.getState();
  await change();
  const live = useAppStore.getState();
  if (live.sessionVersion !== sessionVersion) return false;
  if (currentChat?.id === chatId && live.currentChat?.id === chatId && live.chatVersion === chatVersion) {
    live.clearCurrentChat();
  }
  return true;
}

export function closeDirectConversation(chatId) {
  return closeSelectedAfter(chatId, () => setDirectChatHidden(chatId, true));
}

export function markUnreadAndClose(chatId) {
  return closeSelectedAfter(chatId, () => markConversationUnread(chatId));
}
