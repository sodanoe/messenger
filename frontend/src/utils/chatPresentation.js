import { tr } from '../i18n';

export function groupIcon(channel) {
  return channel?.visibility === 'private' ? '🔒' : channel ? '#' : '👥';
}

export function groupKind(channel, showSlug = false) {
  const label = tr(channel ? channel.visibility === 'private' ? 'Приватный канал' : 'Публичный канал' : 'Закрытая группа');
  return showSlug && channel?.slug ? `#${channel.slug} · ${label}` : label;
}

export function senderDisplayName(message, me, chat) {
  return message.sender_username || (message.sender_id === me?.id ? me?.username : chat?.type === 'direct' ? chat.name : null) || tr('Неизвестный');
}
