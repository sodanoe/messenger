import { tr } from '../i18n';

export function groupIcon(channel) {
  return channel?.visibility === 'private' ? '🔒' : channel ? '#' : '👥';
}

export function groupKind(channel, showSlug = false) {
  const label = tr(channel ? channel.visibility === 'private' ? 'Приватный канал' : 'Публичный канал' : 'Закрытая группа');
  return showSlug && channel?.slug ? `#${channel.slug} · ${label}` : label;
}
