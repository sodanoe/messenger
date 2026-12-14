function isCurrentChat(state, chat, senderId) {
  return state.me?.id === senderId && state.currentChat?.id === chat.id &&
    state.currentChat?.type === chat.type;
}

export function addSentMessage(state, chat, message) {
  if (isCurrentChat(state, chat, message.sender_id)) state.addMessage(message);
}

export function restoreUnsentDraft(state, chat, senderId, input, content) {
  if (input?.value === '' && isCurrentChat(state, chat, senderId)) input.value = content;
}

export function subscribeToChatHistory(store, fetchHistory) {
  const { prependMessages, removeMessage, updateMessageReactions } = store.getState();
  let active = null;

  function merge(page, cursor, initial) {
    const current = store.getState();
    const byId = new Map(current.messages.map((message) => [message.id, message]));
    for (const message of page) {
      if (initial || !byId.has(message.id)) byId.set(message.id, message);
    }
    // A delayed new_message may also have arrived after its deletion or reaction.
    for (const id of active.removed) byId.delete(id);
    for (const [id, reactions] of active.reactions) {
      if (byId.has(id)) byId.set(id, { ...byId.get(id), reactions });
    }
    // Only older IDs can still appear in a later page.
    for (const changes of [active.removed, active.reactions]) {
      for (const id of changes.keys()) {
        if (cursor == null || id >= cursor) changes.delete(id);
      }
    }
    current.setMessages([...byId.values()].sort((a, b) => a.id - b.id), cursor);
  }

  async function load(chat, session) {
    try {
      const { messages, next_cursor: cursor } = await fetchHistory(chat);
      if (active !== session) return;
      session.loading = false;
      merge(messages, cursor, true);
    } catch {
      session.loading = false;
    }
  }

  // MessageList captures this action before awaiting HTTP. Invalidate that
  // closure on each switch (including A → B → A) and cursor advance.
  function bindPage(session, cursor) {
    function applyPage(messages, nextCursor) {
      const current = store.getState();
      if (!session || active !== session || session.loading || cursor == null ||
          current.nextCursor !== cursor || current.prependMessages !== applyPage) return;
      merge(messages, nextCursor, false);
    }
    store.setState({ prependMessages: applyPage });
  }

  function onChange(state, previous) {
    const { currentChat, me } = state;
    if (!previous || currentChat?.id !== previous.currentChat?.id ||
        currentChat?.type !== previous.currentChat?.type ||
        me?.id !== previous.me?.id) {
      active = currentChat && me ? { loading: true, removed: new Set(), reactions: new Map() } : null;
      bindPage(active, state.nextCursor);
      if (active) load(currentChat, active);
      return;
    }
    if (state.nextCursor !== previous.nextCursor) bindPage(active, state.nextCursor);

    if (!active?.loading || state.messages === previous.messages) return;
    const byId = new Map(state.messages.map((message) => [message.id, message]));
    for (const message of previous.messages) {
      const current = byId.get(message.id);
      if (!current) {
        active.removed.add(message.id);
      } else if (current.reactions !== message.reactions) {
        active.reactions.set(message.id, current.reactions);
      }
    }
  }

  // WS actions also carry IDs absent from both snapshots of the message list.
  function mayLoad(id) {
    const { nextCursor } = store.getState();
    return active && (active.loading || (nextCursor != null && id < nextCursor));
  }
  store.setState({
    removeMessage(id) {
      if (mayLoad(id)) active.removed.add(id);
      removeMessage(id);
    },
    updateMessageReactions(id, reactions) {
      if (mayLoad(id)) active.reactions.set(id, reactions);
      updateMessageReactions(id, reactions);
    },
  });
  const unsubscribe = store.subscribe(onChange);
  onChange(store.getState());
  return () => {
    active = null;
    unsubscribe();
    store.setState({ prependMessages, removeMessage, updateMessageReactions });
  };
}
