import assert from 'node:assert/strict';
import { test } from 'node:test';
import { handleNewMessage } from '../src/utils/wsMessageEvents.js';

const group = { id: 21, type: 'group', name: 'Тестовая группа' };
const direct = { id: 22, type: 'direct', name: 'Тестовый собеседник' };

// Поля события из MessageService.send_message, где для групп используется new_message.
const event = {
  type: 'new_message',
  id: 103,
  chat_id: group.id,
  sender_id: 7,
  sender_username: 'test_sender',
  content: 'Новое групповое сообщение',
  created_at: '2026-12-14T12:00:00Z',
  media_url: null,
  reply_to: null,
};

function deliverMessage(currentChat, msg) {
  const calls = { added: [], unread: [], notifications: [], previews: [] };
  const store = {
    currentChat,
    me: { id: 8 },
    chats: [group, direct],
    addMessage: (message) => calls.added.push(message),
    setChatUnread: (...args) => calls.unread.push(args),
    updateChatLastMessage: (...args) => calls.previews.push(args),
  };
  handleNewMessage(msg, store, (...args) => calls.notifications.push(args));
  return calls;
}

test('new_message добавляется в открытую группу сразу при получении', () => {
  const calls = deliverMessage(group, event);

  assert.deepEqual(calls.added, [{
    id: 103,
    content: 'Новое групповое сообщение',
    content_encrypted: null,
    sender_id: 7,
    sender_username: 'test_sender',
    created_at: '2026-12-14T12:00:00Z',
    media_url: null,
    reply_to: null,
    reactions: [],
  }]);
  assert.deepEqual(calls.unread, []);
  assert.deepEqual(calls.notifications, []);
  assert.deepEqual(calls.previews, [[group.id, event.content, event.created_at]]);
});

test('new_message из другой группы отмечает её непрочитанной', () => {
  const calls = deliverMessage(direct, event);

  assert.deepEqual(calls.added, []);
  assert.deepEqual(calls.unread, [[group.id, true]]);
  assert.deepEqual(calls.notifications, [[group.name, event.content]]);
  assert.deepEqual(calls.previews, [[group.id, event.content, event.created_at]]);
});

test('new_message добавляется в открытый личный чат без уведомления', () => {
  const calls = deliverMessage(direct, { ...event, chat_id: direct.id });

  assert.deepEqual(calls.added.map(message => message.id), [event.id]);
  assert.deepEqual(calls.unread, []);
  assert.deepEqual(calls.notifications, []);
  assert.deepEqual(calls.previews, [[direct.id, event.content, event.created_at]]);
});

test('собственное сообщение в открытой группе обновляет только превью', () => {
  const calls = deliverMessage(group, { ...event, sender_id: 8 });

  assert.deepEqual(calls, {
    added: [],
    unread: [],
    notifications: [],
    previews: [[group.id, event.content, event.created_at]],
  });
});
