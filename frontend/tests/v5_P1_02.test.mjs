import assert from 'node:assert/strict';
import { test } from 'node:test';
import { setImmediate } from 'node:timers/promises';
import { subscribeToChatHistory } from '../src/utils/chatHistory.js';
import { createMessageEditedHandler, handleNewMessage } from '../src/utils/wsMessageEvents.js';

const event = { type: 'message_edited', message_id: 103 };
const original = {
  id: 103,
  sender_id: 7,
  content: 'Старый текст',
  reactions: [{ emoji: '👍', user_id: 8 }],
};
const newer = { id: 200, sender_id: 8, content: 'Другое сообщение' };

function client(getMessages, initial = {}) {
  let state = {
    currentChat: { id: 21, type: 'group' },
    me: { id: 8 },
    messages: [original, newer],
    nextCursor: 103,
    hasMore: true,
    setMessages(messages, nextCursor) {
      store.setState({ messages, nextCursor, hasMore: nextCursor !== null });
    },
    addMessage(message) {
      if (!state.messages.some(({ id }) => id === message.id)) {
        store.setState({ messages: [...state.messages, message] });
      }
    },
    updateChatLastMessage() {},
    ...initial,
  };
  const listeners = new Set();
  const store = {
    getState: () => state,
    setState: (update) => {
      const patch = typeof update === 'function' ? update(state) : update;
      if (patch === state) return;
      const previous = state;
      state = { ...state, ...patch };
      listeners.forEach(listener => listener(state, previous));
    },
    subscribe: (listener) => {
      listeners.add(listener);
      return () => listeners.delete(listener);
    },
  };
  return { ...store, receiveEdit: createMessageEditedHandler(store, getMessages) };
}

test('message_edited обновляет текст старого загруженного сообщения у получателя', async () => {
  const edited = { id: original.id, content: 'Новый текст', reactions: [] };
  const history = [
    ...Array.from({ length: 50 }, (_, index) => ({ id: newer.id - index })),
    edited,
  ];
  const calls = [];
  const secondClient = client(async (chatId, cursor) => {
    calls.push([chatId, cursor]);
    return { messages: history.filter(message => !cursor || message.id < cursor).slice(0, 50) };
  });

  await secondClient.receiveEdit(event);

  assert.deepEqual(calls, [[21, 104]]);
  const state = secondClient.getState();
  assert.deepEqual(state.messages, [{ ...original, content: edited.content }, newer]);
  assert.equal(state.nextCursor, 103);
  assert.equal(state.hasMore, true);
});

test('запоздавший ответ не затирает более свежую правку', async () => {
  const respond = [];
  const secondClient = client(() => new Promise(resolve => respond.push(resolve)));
  const first = secondClient.receiveEdit(event);
  const second = secondClient.receiveEdit(event);

  respond[1]({ messages: [{ id: original.id, content: 'Последняя правка' }] });
  await second;
  respond[0]({ messages: [{ id: original.id, content: 'Первая правка' }] });
  await first;

  assert.equal(secondClient.getState().messages[0].content, 'Последняя правка');
});

test('ответ после переключения чата не меняет его историю', async () => {
  const secondClient = client(async () => {
    secondClient.setState(() => ({ currentChat: { id: 22, type: 'direct' }, messages: [newer] }));
    return { messages: [{ id: original.id, content: 'Новый текст' }] };
  });

  await secondClient.receiveEdit(event);

  assert.deepEqual(secondClient.getState().messages, [newer]);
});

test('событие о незагруженном сообщении не запрашивает историю', async () => {
  let calls = 0;
  const secondClient = client(async () => { calls += 1; });

  await secondClient.receiveEdit({ ...event, message_id: 42 });

  assert.equal(calls, 0);
  assert.deepEqual(secondClient.getState().messages, [original, newer]);
});

test('правка до записи устаревшей страницы истории обновляет текст у второго клиента', async () => {
  const stalePage = [original, newer];
  const calls = [];
  const secondClient = client(async (chatId, cursor) => {
    calls.push([chatId, cursor]);
    return { messages: [{ id: original.id, content: 'Актуальный текст' }] };
  });
  secondClient.setState(() => ({ messages: [] }));

  await secondClient.receiveEdit(event);
  await secondClient.receiveEdit(event);
  assert.deepEqual(calls, []);
  secondClient.setState(() => ({ messages: stalePage }));
  await Promise.resolve();

  assert.deepEqual(calls, [[21, 104]]);
  assert.deepEqual(secondClient.getState().messages, [
    { ...original, content: 'Актуальный текст' }, newer,
  ]);
});

test('смена чата отменяет ожидание незагруженного сообщения', async () => {
  let calls = 0;
  const secondClient = client(async () => { calls += 1; });
  secondClient.setState(() => ({ messages: [] }));
  await secondClient.receiveEdit(event);
  secondClient.setState(() => ({ currentChat: { id: 22, type: 'direct' } }));
  secondClient.setState(() => ({ messages: [original] }));
  assert.equal(calls, 0);
});

test('ожидание незагруженного сообщения не переносится при смене типа с тем же ID', async () => {
  const calls = [];
  const secondClient = client(async (...args) => { calls.push(args); }, { messages: [] });
  await secondClient.receiveEdit(event);
  secondClient.setState({ currentChat: { id: 21, type: 'direct' }, messages: [original] });
  assert.deepEqual(calls, []);
});

test('ответ из предыдущего открытия A не применяется после A → B → A', async () => {
  let respond;
  const secondClient = client(() => new Promise(resolve => { respond = resolve; }));
  const group = secondClient.getState().currentChat;
  const pending = secondClient.receiveEdit(event);
  secondClient.setState({ currentChat: { id: 22, type: 'direct' }, messages: [] });
  const reopened = { ...original, content: 'Текст при повторном открытии' };
  secondClient.setState({ currentChat: group, messages: [reopened] });
  respond({ messages: [{ ...original, content: 'Устаревший ответ A' }] });
  await pending;
  assert.deepEqual(secondClient.getState().messages, [reopened]);
});

for (const type of ['direct', 'group']) {
  test(`поздняя первая страница не оставляет старый текст у второго клиента (${type})`, async () => {
    const chat = { id: 21, type };
    const edit = { ...original, content: 'Актуальный текст' };
    const stalePage = { messages: [newer, original], next_cursor: 103 };
    let resolveHistory;
    const initialHistory = new Promise(resolve => { resolveHistory = resolve; });
    let serverMessage = original;
    const calls = [];
    const readHistory = async (chatId, cursor) => {
      calls.push([chatId, cursor]);
      return { messages: chatId === chat.id && serverMessage.id < cursor ? [serverMessage] : [] };
    };
    const firstClient = client(readHistory, {
      currentChat: chat, me: { id: original.sender_id },
    });
    const secondClient = client(readHistory, {
      currentChat: chat, messages: [], nextCursor: null, hasMore: false,
    });
    const stop = subscribeToChatHistory(secondClient, activeChat => {
      assert.deepEqual(activeChat, chat);
      return initialHistory;
    });
    try {
      handleNewMessage({ ...original, type: 'new_message', chat_id: chat.id },
        secondClient.getState(), assert.fail);
      assert.equal(secondClient.getState().messages[0].content, original.content);
      serverMessage = edit;
      await firstClient.receiveEdit(event);
      await secondClient.receiveEdit(event);
      assert.equal(firstClient.getState().messages[0].content, edit.content);
      assert.equal(secondClient.getState().messages[0].content, edit.content);

      resolveHistory(stalePage);
      await setImmediate();
      const { messages, nextCursor, hasMore } = secondClient.getState();
      assert.deepEqual(messages, [edit, newer]);
      assert.equal(nextCursor, 103);
      assert.equal(hasMore, true);
      assert.deepEqual(calls, [[21, 104], [21, 104], [21, 104]]);
    } finally {
      stop();
    }
  });
}
