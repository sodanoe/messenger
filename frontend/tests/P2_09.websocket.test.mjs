import assert from 'node:assert/strict';
import { readFileSync } from 'node:fs';
import { test } from 'node:test';
import { setImmediate } from 'node:timers/promises';
import { runInNewContext } from 'node:vm';
import { createMessageEditedHandler, handleNewMessage } from '../src/utils/wsMessageEvents.js';

// Run the repository's hook and store actions without React, Zustand or a browser.
function load(path, name, bindings) {
  const source = readFileSync(new URL(path, import.meta.url), 'utf8')
    .replace(/^import .*;$/gm, '')
    .replace(/^export default useAppStore;$/m, '')
    .replace('export function useWebSocket', 'function useWebSocket');
  return runInNewContext(`${source}\n${name}`, bindings, { filename: path });
}

// Same subscription semantics as the synthetic client in v5_P1_02.test.mjs.
function create(init) {
  const listeners = new Set();
  const store = () => state;
  store.getState = store;
  store.setState = update => {
    const patch = typeof update === 'function' ? update(state) : update;
    if (patch === state) return;
    const previous = state;
    state = { ...state, ...patch };
    listeners.forEach(fn => fn(state, previous));
  };
  store.subscribe = fn => {
    listeners.add(fn);
    return () => listeners.delete(fn);
  };
  let state = init(store.setState, store);
  return store;
}

const direct = { id: 21, type: 'direct', other_user_id: 7, is_online: false };
const group = { id: 22, type: 'group', name: 'Команда' };
const original = { id: 103, sender_id: 7, content: 'До' };
const other = { id: 104, sender_id: 8, content: 'Другое' };

async function client(currentChat = direct, chats = [direct, group]) {
  const store = load('../src/store/useAppStore.js', 'useAppStore', {
    create, localStorage: { getItem: () => null, removeItem() {} },
  });
  store.setState({ token: 'test', me: { id: 8 }, currentChat, chats, messages: [original, other] });
  const calls = [];
  const toast = text => calls.push(['toast', text]);
  toast.success = text => calls.push(['success', text]);
  const useWebSocket = load('../src/hooks/useWebSocket.js', 'useWebSocket', {
    useAppStore: store, handleNewMessage, createMessageEditedHandler, toast,
    useRef: current => ({ current }), useEffect: effect => effect(),
    useNotifications: () => ({ notifyUser: (...args) => calls.push(['notify', ...args]) }),
    clearInterval, clearTimeout, WebSocket: class {}, API_BASE: () => 'https://test.invalid',
    async api(path, method) {
      if (path === '/auth/ws/ticket' && method === 'POST') return { ticket: 'test' };
      calls.push([path, method]);
      return { chats: [direct, group] };
    },
    async getMessages(chatId, cursor) {
      calls.push(['history', chatId, cursor]);
      return { messages: [{ id: 103, content: 'После' }] };
    },
  });
  const { wsRef } = useWebSocket();
  await setImmediate();
  return {
    calls,
    // Compare plain JSON across VM realms.
    state: () => JSON.parse(JSON.stringify(store())),
    async receive(event) {
      wsRef.current.onmessage({ data: JSON.stringify(event) });
      await setImmediate();
    },
  };
}

for (const chat of [direct, group]) {
  test(`new_message: ${chat.type}, repeated delivery`, async () => {
    const { receive, state, calls } = await client(chat);
    const event = {
      type: 'new_message', chat_id: chat.id, id: 105, sender_id: 7, sender_username: 'test',
      content: 'Текст', created_at: '2026-01-01T00:00:00', media_url: null,
      reply_to: { id: 103, sender_id: 7, content: 'До', media_url: null },
    };
    await receive(event);
    await receive(event);
    const { type, chat_id, ...row } = event;
    assert.deepEqual(state().messages, [original, other, { ...row, content_encrypted: null, reactions: [] }]);
    assert.equal(state().chats.find(c => c.id === chat.id).last_message, event.content);
    assert.deepEqual(calls, []);
  });
}

test('message_edited: history for the current chat, content only', async () => {
  const { receive, state, calls } = await client(group);
  await receive({ type: 'message_edited', message_id: 103 });
  assert.deepEqual(calls, [['history', 22, 104]]);
  assert.deepEqual(state().messages, [{ ...original, content: 'После' }, other]);
});

test('reaction_update: replace and clear the list', async () => {
  const { receive, state } = await client();
  const reaction = { user_id: 7, emoji: '👍' };
  for (const reactions of [[reaction], []]) {
    await receive({ type: 'reaction_update', chat_id: 21, message_id: 103, reactions });
    assert.deepEqual(state().messages, [{ ...original, reactions }, other]);
  }
});

test('message_deleted: remove only the target', async () => {
  const { receive, state } = await client();
  await receive({ type: 'message_deleted', chat_id: 21, message_id: 103 });
  assert.deepEqual(state().messages, [other]);
});

test('group_member_added: notify and reload chats', async () => {
  const { receive, state, calls } = await client(direct, [direct]);
  await receive({ type: 'group_member_added', chat_id: 22, chat_name: group.name });
  assert.deepEqual(calls, [['success', 'Вас добавили в группу «Команда»'], ['/chats/', 'GET']]);
  assert.deepEqual(state().chats, [direct, group]);
});

for (const [event, notice] of [
  [{ type: 'member_removed', chat_id: 22, chat_name: null }, 'Вас удалили из группы «Команда»'],
  [{ type: 'chat_deleted', chat_id: 22 }, 'Группа «Команда» удалена'],
]) {
  test(`${event.type}: close the affected group only`, async () => {
    for (const chat of [group, direct]) {
      const { receive, state, calls } = await client(chat);
      await receive(event);
      assert.deepEqual(calls, [['toast', notice]]);
      assert.deepEqual(state().chats, [direct]);
      assert.deepEqual(state().currentChat, chat === group ? null : direct);
      assert.deepEqual(state().messages, chat === group ? [] : [original, other]);
    }
  });
}

test('user_online / user_offline: match other_user_id', async () => {
  const { receive, state } = await client();
  await receive({ type: 'user_online', user_id: 7 });
  assert.deepEqual(state().chats, [{ ...direct, is_online: true }, group]);
  await receive({ type: 'user_offline', user_id: 7 });
  assert.deepEqual(state().chats, [direct, group]);
});

test('contacts_online: mark listed peers online in already loaded chats', async () => {
  const second = { ...direct, id: 23, other_user_id: 9 };
  const online = { ...direct, id: 24, other_user_id: 10, is_online: true };
  const offline = { ...direct, id: 7, other_user_id: 11 };
  const rest = [group, online, offline];
  const { receive, state } = await client(direct, [direct, second, ...rest]);
  await receive({ type: 'contacts_online', user_ids: [7, 9] });
  assert.deepEqual(state().chats, [{ ...direct, is_online: true }, { ...second, is_online: true }, ...rest]);
  await receive({ type: 'user_offline', user_id: 7 });
  assert.deepEqual(state().chats, [direct, { ...second, is_online: true }, ...rest]);
});

test('contacts_online: ignore invalid lists and never mark groups', async () => {
  const collision = { ...group, other_user_id: 7 };
  const { receive, state } = await client(direct, [direct, collision]);
  for (const user_ids of [undefined, null, '7', 7, {}, [], ['7', null, false]]) {
    await receive({ type: 'contacts_online', user_ids });
    assert.deepEqual(state().chats, [direct, collision]);
  }
  await receive({ type: 'contacts_online', user_ids: [7, 7, 99] });
  assert.deepEqual(state().chats, [{ ...direct, is_online: true }, collision]);
});
