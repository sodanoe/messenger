import assert from 'node:assert/strict';
import { test } from 'node:test';
import { addSentMessage, restoreUnsentDraft, subscribeToChatHistory } from '../src/utils/chatHistory.js';
import { handleNewMessage } from '../src/utils/wsMessageEvents.js';

const direct = { id: 21, type: 'direct' };
const group = { id: 22, type: 'group' };

function message(id, reactions = []) {
  return { id, content: `Сообщение ${id}`, reactions };
}

function setup() {
  const listeners = new Set();
  const requests = [];
  const writes = [];
  let state = {
    me: { id: 7 },
    currentChat: null,
    messages: [],
    nextCursor: null,
    hasMore: false,
    prependMessages(page, nextCursor) {
      update({ messages: [...page, ...state.messages], nextCursor, hasMore: nextCursor !== null });
    },
    removeMessage(id) {
      update({ messages: state.messages.filter((m) => m.id !== id) });
    },
    updateMessageReactions(id, reactions) {
      update({ messages: state.messages.map((m) => m.id === id ? { ...m, reactions } : m) });
    },
    setMessages(messages, nextCursor) {
      writes.push(nextCursor);
      update({ messages, nextCursor, hasMore: nextCursor !== null });
    },
    addMessage(message) {
      if (state.messages.some(({ id }) => id === message.id)) return;
      update({ messages: [...state.messages, message] });
    },
    updateChatLastMessage() {},
  };
  function update(patch) {
    const previous = state;
    state = { ...state, ...patch };
    for (const listener of listeners) listener(state, previous);
  }
  const store = {
    setState: update,
    getState: () => state,
    subscribe(listener) {
      listeners.add(listener);
      return () => listeners.delete(listener);
    },
  };
  const stop = subscribeToChatHistory(store, (chat) => {
    let resolve;
    const promise = new Promise((complete) => {
      resolve = complete;
    });
    requests.push({
      chat,
      resolvePage(messages, next_cursor = null) {
        resolve({ messages, next_cursor });
        return promise;
      },
    });
    return promise;
  });
  return {
    requests,
    writes,
    update,
    stop,
    getState: store.getState,
    open(currentChat) {
      update({ currentChat, messages: [], nextCursor: null, hasMore: false });
    },
    receive(id) {
      handleNewMessage({
        ...message(id),
        type: 'new_message',
        chat_id: state.currentChat.id,
        sender_id: 8,
      }, state, assert.fail);
    },
  };
}

test('ответ отправки A не попадает в B между WS и загрузкой истории', async () => {
  const chat = setup();
  chat.open(direct);
  chat.open(group);
  chat.receive(33);
  const sent = { ...message(32), sender_id: 7 };
  addSentMessage(chat.getState(), direct, sent);
  await chat.requests[1].resolvePage([message(31)], 31);
  assert.deepEqual(chat.getState().messages.map(m => m.id), [31, 33]);
  addSentMessage(chat.getState(), { ...group, type: 'direct' }, sent);
  addSentMessage(chat.getState(), group, { ...sent, sender_id: 8 });
  assert.deepEqual(chat.getState().messages.map(m => m.id), [31, 33]);
  addSentMessage(chat.getState(), group, { ...sent, id: 34 });
  assert.deepEqual(chat.getState().messages.map(m => m.id), [31, 33, 34]);
  chat.getState().prependMessages([message(30), message(29)], null);
  assert.deepEqual(chat.getState().messages.map(m => m.id), [29, 30, 31, 33, 34]);
  assert.equal(chat.getState().nextCursor, null);
  assert.equal(chat.getState().hasMore, false);
  chat.stop();
});

test('ошибка отправки не восстанавливает черновик в другом чате или поверх нового текста', () => {
  const chat = setup();
  chat.open(direct);
  chat.open(group);
  const input = { value: '' };
  restoreUnsentDraft(chat.getState(), direct, 7, input, 'черновик A');
  assert.equal(input.value, '');
  input.value = 'новый черновик B';
  restoreUnsentDraft(chat.getState(), group, 7, input, 'старый черновик B');
  assert.equal(input.value, 'новый черновик B');
  input.value = '';
  restoreUnsentDraft(chat.getState(), group, 8, input, 'чужой черновик');
  assert.equal(input.value, '');
  restoreUnsentDraft(chat.getState(), group, 7, input, 'старый черновик B');
  assert.equal(input.value, 'старый черновик B');
  chat.stop();
});

test('запоздавшая история личного чата сохраняет историю группы и её WS-сообщения', async () => {
  const chat = setup();
  chat.open(direct);
  chat.open(group);
  assert.deepEqual(chat.requests.map(({ chat }) => chat), [direct, group]);

  chat.receive(33);
  chat.receive(32);
  const groupMessage = message(32, [{ emoji: '👍', count: 1 }]);
  await chat.requests[1].resolvePage([groupMessage, message(31)], 31);
  chat.receive(34);
  const current = chat.getState();
  assert.deepEqual(current.messages.map(({ id }) => id), [31, 32, 33, 34]);
  assert.deepEqual(current.messages[1], groupMessage);

  await chat.requests[0].resolvePage([message(10)], 10);
  assert.equal(chat.getState(), current);
  assert.equal(chat.getState().nextCursor, 31);
  assert.deepEqual(chat.writes, [31]);
  chat.stop();
});

test('ответ от первого открытия чата отклоняется после A → B → A', async () => {
  const chat = setup();
  chat.open(direct);
  chat.open(group);
  chat.open(direct);

  chat.receive(15);
  await chat.requests[0].resolvePage([message(10)], 10);
  assert.deepEqual(chat.getState().messages.map(({ id }) => id), [15]);
  assert.deepEqual(chat.writes, []);

  await chat.requests[2].resolvePage([message(14)]);
  assert.deepEqual(chat.getState().messages.map(({ id }) => id), [14, 15]);
  assert.deepEqual(chat.writes, [null]);
  chat.stop();
});

test('загрузка сохраняет изменение реакций и удаление уже полученного сообщения', async () => {
  const chat = setup();
  chat.open(group);
  chat.receive(32);
  chat.receive(33);

  const reactions = [{ emoji: '👍', count: 1 }];
  const [reacted] = chat.getState().messages;
  chat.update({ messages: [{ ...reacted, reactions }] });
  await chat.requests[0].resolvePage([message(33), message(32), message(31)]);

  assert.deepEqual(chat.getState().messages, [message(31), message(32, reactions)]);
  chat.stop();
});

test('закрытие подписки отклоняет незавершённый запрос', async () => {
  const chat = setup();
  chat.open(direct);
  chat.stop();
  await chat.requests[0].resolvePage([message(10)], 10);
  assert.deepEqual(chat.writes, []);
});

test('догрузка A после переключения на B не меняет сообщения WS, курсор и hasMore B', async () => {
  const chat = setup();
  chat.open(direct);
  await chat.requests[0].resolvePage([message(10)], 10);
  // Как в MessageList.loadMore, ссылка захвачена до ожидания HTTP.
  const appendOlderA = chat.getState().prependMessages;

  chat.open(group);
  chat.receive(33);
  await chat.requests[1].resolvePage([message(31)], 31);
  chat.receive(34);
  const before = chat.getState();
  appendOlderA([message(9)], null);

  assert.equal(chat.getState(), before);
  assert.deepEqual(before.messages.map((m) => m.id), [31, 33, 34]);
  assert.equal(before.nextCursor, 31);
  assert.equal(before.hasMore, true);
  chat.stop();
});

test('догрузка привязана к открытию чата и курсору, даже при возврате A → B → A', async () => {
  const chat = setup();
  chat.open(direct);
  await chat.requests[0].resolvePage([message(10)], 10);
  const stale = chat.getState().prependMessages;
  chat.open(group);
  chat.open(direct);
  await chat.requests[2].resolvePage([message(10)], 10);
  const current = chat.getState();
  stale([message(8)], null);
  assert.equal(chat.getState(), current);

  chat.receive(11);
  current.prependMessages([message(9), message(10)], 9);
  const advanced = chat.getState();
  assert.deepEqual(advanced.messages.map((m) => m.id), [9, 10, 11]);
  assert.equal(advanced.nextCursor, 9);
  current.prependMessages([message(8)], null);
  assert.equal(chat.getState(), advanced);
  chat.stop();
  advanced.prependMessages([message(8)], null);
  assert.deepEqual(chat.writes, [10, 10, 9]);
});

test('WS до появления сообщения в первой и следующей страницах сохраняет удаления и реакции', async () => {
  const chat = setup();
  chat.open(group);
  const reactions = [{ emoji: '👍', count: 1 }];
  chat.getState().removeMessage(32);
  chat.getState().updateMessageReactions(31, reactions);
  await chat.requests[0].resolvePage([message(32), message(31)], 31);
  assert.deepEqual(chat.getState().messages, [message(31, reactions)]);

  const page = chat.getState().prependMessages;
  chat.getState().removeMessage(30);
  chat.getState().updateMessageReactions(29, []);
  chat.receive(33);
  page([message(29, reactions), message(30)], null);
  assert.deepEqual(chat.getState().messages.slice(0, 2), [message(29), message(31, reactions)]);
  assert.deepEqual(chat.getState().messages.map((m) => m.id), [29, 31, 33]);
  assert.equal(chat.getState().hasMore, false);
  chat.stop();
});
