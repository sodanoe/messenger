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
  const { prependMessages, removeMessage, updateMessageReactions, recoverHistory } = store.getState();
  let active = null;

  function merge(page, cursor, initial, recovery) {
    const current = store.getState();
    const byId = new Map(current.messages.map((message) => [message.id, message]));
    // Replace only the snapshot we actually re-read. Keep concurrent arrivals.
    if (recovery) {
      for (const id of recovery.snapshot) byId.delete(id);
    }
    for (const message of page) {
      if (initial || !byId.has(message.id)) byId.set(message.id, message);
    }
    // A delayed new_message may also have arrived after its deletion or reaction.
    for (const changes of recovery ? [active, recovery] : [active]) {
      for (const id of changes.removed) byId.delete(id);
      for (const [id, reactions] of changes.reactions) {
        if (byId.has(id)) byId.set(id, { ...byId.get(id), reactions });
      }
    }
    if (recovery) {
      for (const [id, content] of recovery.edits) {
        if (byId.has(id)) byId.set(id, { ...byId.get(id), content });
      }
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
      if (active !== session || !session.loading) return;
      session.loading = false;
      const recovery = session.recovery;
      if (recovery) {
        for (const row of messages) recovery.snapshot.add(row.id);
        session.recovery = null; // The initial GET is not a live edit.
      }
      merge(messages, cursor, true);
      session.recovery = recovery;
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

    if ((!active?.loading && !active?.recovery) || state.messages === previous.messages) return;
    const byId = new Map(state.messages.map((message) => [message.id, message]));
    for (const message of previous.messages) {
      const current = byId.get(message.id);
      if (!current) {
        if (active.loading) active.removed.add(message.id);
        active.recovery?.removed.add(message.id);
      } else {
        if (current.content !== message.content) active.recovery?.edits.set(message.id, current.content);
        if (current.reactions !== message.reactions) {
          if (active.loading) active.reactions.set(message.id, current.reactions);
          active.recovery?.reactions.set(message.id, current.reactions);
        }
      }
    }
  }

  // WS actions also carry IDs absent from both snapshots of the message list.
  function mayLoad(id) {
    const { nextCursor } = store.getState();
    return active && (active.loading || (nextCursor != null && id < nextCursor));
  }
  store.setState({
    async recoverHistory(getMessages) {
      const session = active;
      if (!session) return;
      // A send during the outage can already be newer than the entire gap.
      // Walk back to the loaded window, not the newest visible ID.
      const { currentChat, nextCursor: boundary, messages } = store.getState();
      const inWindow = row => boundary == null || row.id >= boundary;
      const recovery = {
        snapshot: new Set(messages.filter(inWindow).map(row => row.id)),
        removed: new Set(), reactions: new Map(), edits: new Map(),
      };
      session.recovery = recovery;
      const rows = [];
      let cursor = null;
      try {
        do {
          const page = await getMessages(currentChat.id, cursor);
          if (active !== session || session.recovery !== recovery) return;
          const next = page.next_cursor;
          if (next !== null && (!Number.isSafeInteger(next) || next <= 0 ||
              (cursor !== null && next >= cursor))) return;
          for (const row of page.messages) {
            if (inWindow(row)) rows.push(row);
          }
          cursor = next;
        } while (cursor != null && (boundary == null || cursor > boundary));
      } catch {
        // Never publish a partial window. Retry on the next reconnect.
        return;
      } finally {
        if (session.recovery === recovery) session.recovery = null;
      }
      session.loading = false;
      merge(rows, boundary == null ? null : store.getState().nextCursor, true, recovery);
    },
    removeMessage(id) {
      active?.recovery?.removed.add(id);
      if (mayLoad(id)) active.removed.add(id);
      removeMessage(id);
    },
    updateMessageReactions(id, reactions) {
      active?.recovery?.reactions.set(id, reactions);
      if (mayLoad(id)) active.reactions.set(id, reactions);
      updateMessageReactions(id, reactions);
    },
  });
  const unsubscribe = store.subscribe(onChange);
  onChange(store.getState());
  return () => {
    active = null;
    unsubscribe();
    store.setState({ prependMessages, removeMessage, updateMessageReactions, recoverHistory });
  };
}
