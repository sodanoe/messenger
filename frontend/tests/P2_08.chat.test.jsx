import { act } from 'react';
import { createRoot } from 'react-dom/client';
import { afterEach, beforeEach, expect, test, vi } from 'vitest';
import ChatWindow from '../src/components/ChatWindow/ChatWindow.jsx';
import { useWebSocket } from '../src/hooks/useWebSocket.js';
import useAppStore from '../src/store/useAppStore.js';

const origin = 'https://messenger.invalid';
const direct = { id: 11, type: 'direct', name: 'Chat A' };
const group = { id: 22, type: 'group', name: 'Chat B' };
const noop = () => {};
const historyPath = (chat) => `/chats/${chat.id}/messages`;
const message = (id, content) => ({
  id, content, sender_id: 2, sender_username: 'Peer',
  created_at: '2026-01-01T10:00:00Z',
});
const page = (messages, next_cursor = null) => ({ messages, next_cursor });

function ChatWithSocket() {
  useWebSocket();
  return <ChatWindow setShowContactPanel={noop} setSearchOpen={noop} />;
}

let host, root, socket, responses, unexpectedRequests;

// Fail closed: no call falls through to the native fetch or WebSocket.
function reply(path, body, method = 'GET') {
  const key = `${method} ${origin}${path}`;
  if (!responses.has(key)) responses.set(key, []);
  responses.get(key).push(body);
}

function deferReply(path) {
  let resolve;
  reply(path, new Promise((done) => { resolve = done; }));
  return (body) => act(async () => { resolve(body); });
}

beforeEach(() => {
  responses = new Map();
  unexpectedRequests = [];
  socket = null;
  reply('/emojis/', { emojis: [] });
  reply('/auth/ws/ticket', { ticket: 'fixture-ticket' }, 'POST');
  vi.stubEnv('VITE_API_URL', origin);
  vi.stubGlobal('IS_REACT_ACT_ENVIRONMENT', true);
  // jsdom has no layout; scrolling animations are not part of these assertions.
  vi.stubGlobal('requestAnimationFrame', () => 1);
  vi.stubGlobal('fetch', vi.fn(async (url, { method = 'GET' } = {}) => {
    const key = `${method} ${url}`;
    const queue = responses.get(key);
    if (!queue?.length) {
      unexpectedRequests.push(key);
      throw new Error(`Unexpected request: ${key}`);
    }
    const body = await queue.shift();
    return { ok: true, status: 200, json: async () => body };
  }));
  vi.stubGlobal('WebSocket', class {
    constructor(url) {
      expect(url).toBe('wss://messenger.invalid/ws?ticket=fixture-ticket');
      socket = this;
    }
    close = vi.fn();
  });

  const store = useAppStore.getState();
  store.setMe({ id: 1 });
  store.setToken('fixture-token');
  store.setChats([direct, group]);
  host = document.createElement('div');
  document.body.append(host);
  root = createRoot(host);
});

async function unmount() {
  if (!root) return;
  await act(async () => root.unmount());
  root = null;
}

afterEach(async () => {
  try {
    await unmount();
    useAppStore.setState(useAppStore.getInitialState(), true);
    expect(unexpectedRequests).toEqual([]);
    expect([...responses].filter(([, queue]) => queue.length).map(([key]) => key)).toEqual([]);
  } finally {
    host.remove();
    localStorage.clear();
    vi.unstubAllEnvs();
    vi.unstubAllGlobals();
  }
});

async function mount(chat) {
  useAppStore.getState().setCurrentChat(chat);
  await act(async () => root.render(<ChatWithSocket />));
  expect(socket?.onmessage).toBeTypeOf('function');
}

async function selectChat(chat) {
  await act(async () => { useAppStore.getState().setCurrentChat(chat); });
}

async function receive(event) {
  await act(async () => socket.onmessage({ data: JSON.stringify(event) }));
}

function expectRows(...expected) {
  const rows = [...host.querySelectorAll('[data-msg-id]')];
  expect(rows.map((row) => row.dataset.msgId)).toEqual(expected.map(({ id }) => String(id)));
  rows.forEach((row, i) => expect(row.textContent).toContain(expected[i].content));
}

test('renders history in chronological order rather than API order', async () => {
  const older = message(101, 'First historical message');
  const newer = { ...message(102, 'Second historical message'), created_at: '2026-01-01T10:01:00Z' };
  reply(historyPath(direct), page([newer, older]));

  await mount(direct);

  expectRows(older, newer);
});

test('keeps chat B history and cursor when chat A responds after the switch', async () => {
  const finishA = deferReply(historyPath(direct));
  const rowB = message(201, 'History for B');
  reply(historyPath(group), page([rowB], 201));
  await mount(direct);
  expectRows();

  await selectChat(group);
  expectRows(rowB);
  await finishA(page([message(101, 'Late history for A')], 101));

  expect(host.textContent).toContain(group.name);
  expectRows(rowB);
  expect(useAppStore.getState().nextCursor).toBe(201);
});

test.each([direct, group])('renders a WS edit only once despite late $type history', async (chat) => {
  const original = message(301, 'Original receiver text');
  const edited = { ...original, content: 'Updated receiver text' };
  const finishHistory = deferReply(historyPath(chat));
  const editPath = `${historyPath(chat)}?cursor=302`;
  reply(editPath, page([edited]));
  reply(editPath, page([edited]));
  await mount(chat);

  await receive({ type: 'new_message', chat_id: chat.id, ...original });
  expectRows(original);

  await receive({ type: 'message_edited', message_id: original.id });
  expectRows(edited);
  expect(host.textContent).not.toContain(original.content);

  await finishHistory(page([original]));
  expectRows(edited);
  expect(host.textContent).not.toContain(original.content);
});

test('unmount detaches history loading and clears mounted UI resources', async () => {
  const finishHistory = deferReply(historyPath(direct));
  await mount(direct);
  expect(useAppStore.getState().inputRef?.current).toBe(host.querySelector('textarea'));
  expect(host.querySelector('textarea')).not.toBeNull();
  const { prependMessages, removeMessage, updateMessageReactions } = useAppStore.getInitialState();
  expect(useAppStore.getState().prependMessages).not.toBe(prependMessages);

  await unmount();
  expect(host.childElementCount).toBe(0);
  expect(socket.close).toHaveBeenCalledTimes(1);
  expect(useAppStore.getState()).toMatchObject({
    inputRef: null, prependMessages, removeMessage, updateMessageReactions,
  });

  // Resolve while the original chat is still selected; a chat switch alone must
  // not be what makes the late response harmless.
  await finishHistory(page([message(101, 'History after teardown')], 101));
  expect(useAppStore.getState()).toMatchObject({ messages: [], nextCursor: null });
  await selectChat(group); // No further request is expected from an unmounted window.
});
