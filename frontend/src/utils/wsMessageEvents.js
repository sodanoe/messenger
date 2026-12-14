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

export function createMessageEditedHandler({ getState, setState, subscribe }, getMessages) {
  const edits = new Map();
  let unsubscribe;

  function stopIfIdle() {
    if (edits.size) return;
    unsubscribe?.();
    unsubscribe = undefined;
  }

  function watchChat({ currentChat, me }) {
    if (unsubscribe) return;
    unsubscribe = subscribe((state, previous) => {
      if (state.currentChat?.id !== currentChat.id || state.currentChat?.type !== currentChat.type ||
          state.me?.id !== me?.id) {
        edits.clear();
      } else if (state.messages !== previous.messages) {
        const byId = new Map(state.messages.map(message => [message.id, message]));
        for (const [id, edit] of edits) {
          const message = byId.get(id);
          if (edit.status === 'waiting' && message) {
            void refresh(id, edit, currentChat.id);
          } else if (edit.status !== 'waiting' && !message) {
            edits.delete(id);
          } else if (edit.status === 'watching' && message.content !== edit.content) {
            // P1-06's first page can replace an already edited WS row. Re-read
            // from the server once instead of replaying possibly stale text.
            void refresh(id, edit, currentChat.id, false);
          }
        }
      }
      stopIfIdle();
    });
  }

  async function refresh(messageId, edit, chatId, watchReplacement = true) {
    edit.status = 'loading';
    try {
      // The shared history cursor is exclusive. Start at the edited message.
      const { messages: history } = await getMessages(chatId, messageId + 1);
      if (edits.get(messageId) !== edit) return;

      const edited = history.find(message => message.id === messageId);
      if (typeof edited?.content !== 'string') return;

      setState((state) => {
        const row = state.messages.find(message => message.id === messageId);
        if (!row || row.content === edited.content) return state;
        return { messages: state.messages.map(message =>
          message === row ? { ...row, content: edited.content } : message
        ) };
      });
      if (watchReplacement) {
        edit.status = 'watching';
        edit.content = edited.content;
      }
    } catch {
      // History may be unavailable while a chat is being closed or deleted.
    } finally {
      if (edits.get(messageId) === edit && edit.status !== 'watching') edits.delete(messageId);
      stopIfIdle();
    }
  }

  async function handleMessageEdited({ message_id: messageId }) {
    const state = getState();
    if (!state.currentChat || !Number.isSafeInteger(messageId) || !Number.isSafeInteger(messageId + 1)) return;

    const edit = { status: 'waiting' };
    edits.set(messageId, edit);
    watchChat(state);
    // The edit may arrive before the first or a later page makes the row visible.
    if (state.messages.some(message => message.id === messageId)) {
      await refresh(messageId, edit, state.currentChat.id);
    }
  }

  return handleMessageEdited;
}
