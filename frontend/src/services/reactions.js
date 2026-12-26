import { api } from './api';

// Both the main timeline and thread panel use the same add/remove contract.
export function toggleReaction(chatId, messageId, emoji, reactions = [], userId) {
  const path = `/chats/${chatId}/messages/${messageId}/reactions`;
  const mine = reactions.some(reaction => reaction.emoji === emoji && reaction.user_id === userId);
  return mine ? api(`${path}/${encodeURIComponent(emoji)}`, 'DELETE') : api(path, 'POST', { emoji });
}

export function groupReactions(reactions = [], userId) {
  const groups = new Map();
  for (const reaction of reactions) {
    const group = groups.get(reaction.emoji) || { emoji: reaction.emoji, count: 0, mine: false, customUrl: null };
    group.count++;
    group.mine ||= reaction.user_id === userId;
    group.customUrl ||= reaction.custom_emoji_url || null;
    groups.set(reaction.emoji, group);
  }
  return [...groups.values()];
}

export function reactionPickerPosition(rect, viewportWidth, viewportHeight, viewportTop = 0) {
  const margin = 12;
  const width = Math.min(352, Math.max(1, viewportWidth - margin * 2));
  const height = Math.min(500, Math.max(1, viewportHeight - margin * 2));
  let top = rect.top - height - margin;
  if (top < viewportTop + margin) top = Math.min(rect.bottom + margin, viewportTop + viewportHeight - height - margin);
  const left = Math.max(margin, Math.min(rect.left + rect.width / 2 - width / 2, viewportWidth - width - margin));
  return { top: Math.max(viewportTop + margin, Math.min(top, viewportTop + viewportHeight - height - margin)), left };
}
