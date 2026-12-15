import assert from 'node:assert/strict';
import { readFileSync } from 'node:fs';
import { test } from 'node:test';
import { setImmediate } from 'node:timers/promises';
import { runInNewContext } from 'node:vm';
import { subscribeToChatHistory } from '../src/utils/chatHistory.js';
import { createMessageEditedHandler, handleNewMessage } from '../src/utils/wsMessageEvents.js';

// As in P2_09: execute the hook and store, replacing browser and React bindings.
function load(path, name, bindings) {
  const source = readFileSync(new URL(path, import.meta.url), 'utf8')
    .replace(/^import .*;$/gm, '')
    .replace(/^export default useAppStore;$/m, '')
    .replace('export function useWebSocket', 'function useWebSocket');
  return runInNewContext(`${source}\n${name}`, bindings, { filename: path });
}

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

const rows = (first, last) => Array.from({ length: last - first + 1 }, (_, i) =>
  ({ id: first + i, content: `m${first + i}`, sender_id: 7, reactions: [] }));
const page = (messages, next_cursor = null) => ({ messages, next_cursor });

async function client(getMessages, type = 'direct', initial = () => page(rows(3, 4), 3)) {
  const store = load('../src/store/useAppStore.js', 'useAppStore', {
    create, localStorage: { getItem: () => null, setItem() {}, removeItem() {} },
  });
  store.setState({ token: 'test', me: { id: 8 }, currentChat: { id: 21, type } });
  subscribeToChatHistory(store, initial);
  let retry;
  const hook = load('../src/hooks/useWebSocket.js', 'useWebSocket', {
    useAppStore: store, handleNewMessage, createMessageEditedHandler, getMessages,
    useRef: current => ({ current }), useEffect: effect => effect(),
    useNotifications: () => ({}), WebSocket: class { close() {} }, API_BASE: () => 'https://test.invalid',
    api: async () => ({ ticket: 'test' }), setTimeout: fn => { retry = fn; },
    clearTimeout() {}, setInterval() {}, clearInterval() {},
  });
  const { wsRef } = hook();
  await setImmediate();
  wsRef.current.onopen();
  return {
    store, ids: () => Array.from(store().messages, m => m.id),
    receive: event => wsRef.current.onmessage({ data: JSON.stringify({ chat_id: 21, ...event }) }),
    async reconnect() {
      wsRef.current.onclose();
      await retry();
      wsRef.current.onopen();
      await setImmediate();
    },
  };
}

function deferred() {
  let resolve;
  const promise = new Promise(done => { resolve = done; });
  return { promise, resolve };
}

test('live edits, reactions and deletes win over a pending page; older pagination survives', async () => {
  const pending = deferred();
  const c = await client((id, cursor) => cursor === 5
    ? page([{ id: 4, content: 'edited' }]) : pending.promise);
  await c.reconnect();
  c.receive({ type: 'message_edited', message_id: 4 });
  c.receive({ type: 'message_deleted', message_id: 5 });
  c.receive({ type: 'reaction_update', message_id: 6, reactions: ['new'] });
  for (const id of [8, 7, 7]) c.receive({ type: 'new_message', sender_id: 7, id, content: `m${id}` });
  await setImmediate();
  c.store().prependMessages(rows(1, 2), null);
  pending.resolve(page(rows(3, 7), 3));
  await setImmediate();
  assert.deepEqual(c.ids(), [1, 2, 3, 4, 6, 7, 8]);
  assert.equal(c.store().messages[3].content, 'edited');
  assert.equal(c.store().messages[4].reactions[0], 'new');
  assert.equal(c.store().nextCursor, null);
});

for (const timing of ['during', 'after']) {
  test(`previous socket edit GET resolved ${timing} recovery cannot overwrite newer text`, async () => {
    const oldEdit = deferred();
    const recovery = deferred();
    const cursors = [];
    const c = await client((id, cursor) => {
      cursors.push(cursor);
      if (cursor === 5) return oldEdit.promise;
      if (cursor === 4) return page([{ id: 3, content: 'live' }]);
      return recovery.promise;
    });
    c.receive({ type: 'message_edited', message_id: 4 });
    await c.reconnect();
    c.receive({ type: 'message_edited', message_id: 3 });
    await setImmediate();
    assert.deepEqual(cursors, [5, null, 4]);
    const latest = page([{ id: 4, content: 'latest' }, { id: 3, content: 'm3' }], 3);
    if (timing === 'after') {
      recovery.resolve(latest);
      await setImmediate();
      assert.equal(c.store().messages[1].content, 'latest');
    }
    oldEdit.resolve(page([{ id: 4, content: 'older' }]));
    await setImmediate();
    if (timing === 'during') {
      recovery.resolve(latest);
      await setImmediate();
    }
    assert.deepEqual(c.ids(), [3, 4]);
    assert.equal(c.store().messages[1].content, 'latest');
    assert.equal(c.store().messages[0].content, 'live');
  });
}

test('latest recovery reconciles offline deletes and edits, ignoring late previous GET', async () => {
  const first = deferred();
  let calls = 0;
  const c = await client(() => ++calls === 1 ? first.promise : page([{ id: 4, content: 'new' }]));
  await c.reconnect();
  await c.reconnect();
  first.resolve(page(rows(3, 5)));
  await setImmediate();
  assert.deepEqual(c.ids(), [4]);
  assert.equal(c.store().messages[0].content, 'new');
});

test('failed second page leaves current window intact for next retry', async () => {
  let calls = 0;
  const c = await client(async () => {
    calls++;
    if (calls === 1) return page(rows(7, 8), 7);
    if (calls === 2) throw Error('offline');
    return page(rows(3, 9));
  });
  await c.reconnect();
  assert.equal(calls, 2);
  assert.deepEqual(c.ids(), [3, 4]);
  await c.reconnect();
  assert.deepEqual(c.ids(), [3, 4, 5, 6, 7, 8, 9]);
});

for (const change of ['chat', 'user', 'type']) {
  test(`late response ignored after ${change} A-B-A`, async () => {
    const pending = deferred();
    let calls = 0;
    const c = await client(() => { calls++; return pending.promise; });
    await c.reconnect();
    assert.equal(calls, 1);
    const { currentChat, me } = c.store();
    if (change === 'user') {
      c.store.setState({ me: { id: 99 } });
      c.store.setState({ me });
    } else {
      c.store().setCurrentChat(change === 'chat' ? { ...currentChat, id: 99 } : { ...currentChat, type: 'group' });
      c.store().setCurrentChat(currentChat);
    }
    pending.resolve(page(rows(3, 8)));
    await setImmediate();
    assert.deepEqual(c.ids(), [3, 4]);
  });
}

test('a delayed WS row outside the requested window is not discarded', async () => {
  const c = await client(() => page(rows(3, 5), 3));
  c.receive({ type: 'new_message', sender_id: 7, id: 2, content: 'm2' });
  await c.reconnect();
  assert.deepEqual(c.ids(), [2, 3, 4, 5]);
  c.store().prependMessages(rows(1, 2), null);
  assert.deepEqual(c.ids(), [1, 2, 3, 4, 5]);
});

test('non-advancing cursor aborts without publishing a partial response', async () => {
  let calls = 0;
  const c = await client(() => ++calls <= 2 ? page(rows(7, 8), 7) : page([]));
  await c.reconnect();
  assert.equal(calls, 2);
  assert.deepEqual(c.ids(), [3, 4]);
});

test('late initial history cannot replace a completed recovery', async () => {
  const initial = deferred();
  const c = await client(() => page([{ id: 4, content: 'new' }]), 'group', () => initial.promise);
  await c.reconnect();
  initial.resolve(page(rows(3, 4), 3));
  await setImmediate();
  assert.deepEqual(c.ids(), [4]);
  assert.equal(c.store().messages[0].content, 'new');
  assert.equal(c.store().nextCursor, null);
});

for (const type of ['direct', 'group']) {
  test(`${type}: reconnect bridges multiple pages even after a newer local send`, async () => {
    const calls = [];
    const c = await client(async (id, cursor) => {
      calls.push([id, cursor]);
      const messages = rows(1, (cursor ?? 116) - 1).reverse().slice(0, 50);
      return page(messages, messages.length === 50 ? messages.at(-1).id : null);
    }, type, () => page(rows(6, 9), 6));
    assert.deepEqual(calls, []);
    c.store().prependMessages(rows(3, 5), 3);
    c.store().addMessage({ id: 115, sender_id: 8 });
    await c.reconnect();
    assert.deepEqual(calls, [[21, null], [21, 66], [21, 16]]);
    await c.reconnect();
    assert.equal(calls.length, 6);
    assert.deepEqual(c.ids(), rows(3, 115).map(m => m.id));
    assert.equal(c.store().nextCursor, 3);
    assert.equal(c.store().hasMore, true);
  });
}
