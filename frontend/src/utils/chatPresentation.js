import { tr } from '../i18n';
import { normalizeDate } from './format';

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


// Work-mode grouping follows conversation order, not the mounted viewport.
// A different sender, date, or >5 minutes of inactivity starts a new group.
export function startsSenderGroup(previous, current) {
  if (!previous || !current?.sender_id || previous.sender_id !== current.sender_id) return true;
  const before = new Date(normalizeDate(previous.created_at));
  const now = new Date(normalizeDate(current.created_at));
  const gap = now.getTime() - before.getTime();
  return !Number.isFinite(gap) || gap < 0 || gap > 5 * 60 * 1000 || before.toDateString() !== now.toDateString();
}

export function differentMessageDay(previous, current) {
  if (!previous || !current) return true;
  return new Date(normalizeDate(previous.created_at)).toDateString() !== new Date(normalizeDate(current.created_at)).toDateString();
}

export function messageMentionsViewer(message, viewerId) {
  return Boolean(viewerId && message?.sender_id!==viewerId &&
    (message?.mentions?.some(mention=>mention.user_id===viewerId) || message?.group_mentioned===true));
}
