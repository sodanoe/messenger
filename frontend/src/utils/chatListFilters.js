// Partition after filtering to avoid duplicating a favorite in regular sections.
export function partitionConversations(chats, filter = 'all') {
  const visible = (Array.isArray(chats) ? chats : []).filter(chat => !chat.hidden && (
    filter === 'all' ||
    (filter === 'unread' && chat.has_unread) ||
    (filter === 'direct' && chat.type === 'direct') ||
    (filter === 'channel' && Boolean(chat.channel)) ||
    (filter === 'group' && chat.type === 'group' && !chat.channel) ||
    (filter === 'archive' && chat.archived)
  ));
  return {
    favorites: visible.filter(chat => !chat.archived && chat.favorite),
    active: visible.filter(chat => !chat.archived && !chat.favorite),
    archived: visible.filter(chat => chat.archived),
  };
}
