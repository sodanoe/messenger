// Из корня репозитория, Node 24.
// node --experimental-vm-modules --test tests/review-client.test.mjs
// Браузер и сетевые подключения не нужны. Подменяем только зависимости.
// Проверяется состояние приложения, рендер React эти тесты не покрывают.
import { test } from 'node:test';
import assert from 'node:assert/strict';
import { readFile } from 'node:fs/promises';
import { resolve, dirname } from 'node:path';
import { setImmediate as tick } from 'node:timers/promises';
import vm from 'node:vm';

function createStore(initialize) {
  let state;
  const get = () => state;
  function set(update, replace = false) {
    const patch = typeof update === 'function' ? update(state) : update;
    state = replace ? patch : { ...state, ...patch };
  }
  state = initialize(set, get);
  return Object.assign((select = get) => select(state), { getState: get, setState: set });
}

function mockToken(sub, sid, exp = 1) {
  return 'mock.' + Buffer.from(JSON.stringify({ sub, sid, exp })).toString('base64url') + '.test';
}

async function setup(respond) {
  const root = resolve('frontend/src');
  const storage = new Map();
  const calls = [];
  const notifications = [];
  const sockets = [];
  const effects = [];
  class MockSocket {
    constructor(url) {
      assert.equal(new URL(url).origin, 'wss://messenger.test');
      assert.equal(new URL(url).pathname, '/api/v1/ws');
      this.url = url;
      sockets.push(this);
    }
    close() {}
    receive(data) { this.onmessage({ data: JSON.stringify(data) }); }
  }
  class MockReader {
    readAsDataURL() {
      this.result = 'data:image/png;base64,AA==';
      this.onload({ target: this });
    }
  }
  const context = vm.createContext({
    crypto, atob, AbortSignal, FileReader: MockReader,
    console, Blob, FormData, File, Response, Headers, AbortController, URLSearchParams,
    setTimeout, clearTimeout, setInterval, clearInterval,
    WebSocket: MockSocket,
    window: { location: { origin: 'https://messenger.test' }, addEventListener() {}, removeEventListener() {} },
    document: { hidden: false, addEventListener() {}, removeEventListener() {} },
    localStorage: {
      getItem: key => storage.get(key) ?? null,
      setItem: (key, value) => storage.set(key, String(value)),
      removeItem: key => storage.delete(key),
    },
    fetch: async (wireUrl, opts = {}) => {
      const target = new URL(wireUrl);
      assert.equal(target.origin, 'https://messenger.test');
      assert.ok(target.pathname.startsWith('/api/v1/'), `Unexpected API path ${wireUrl}`);
      const url = target.pathname.slice('/api/v1'.length) + target.search;
      calls.push({ url, wireUrl, opts });
      if (url === '/auth/ws/ticket') return Response.json({ ticket: 'mock' });
      if (respond) return respond(url, opts);
      throw new Error('Unexpected request ' + url);
    },
  });
  const mocks = new Map([
    ['zustand', { create: createStore }],
    ['react', {
      useRef: current => ({ current }),
      useEffect: fn => effects.push(fn),
    }],
    ['react-hot-toast', { default: () => {} }],
    [resolve(root, 'hooks/useNotifications.js'), {
      useNotifications: () => ({ notifyUser: (...args) => notifications.push(args) }),
    }],
  ]);
  const cache = new Map();
  async function getModule(key) {
    if (!cache.has(key)) {
      cache.set(key, (async () => {
        if (mocks.has(key)) {
          const values = mocks.get(key);
          return new vm.SyntheticModule(Object.keys(values), function () {
            for (const [name, value] of Object.entries(values)) this.setExport(name, value);
          }, { context, identifier: key });
        }
        if (!key.startsWith(root + '/')) throw new Error('No mock for ' + key);
        return new vm.SourceTextModule(await readFile(key, 'utf8'), {
          context, identifier: key, initializeImportMeta: meta => { meta.env = {}; },
        });
      })());
    }
    return cache.get(key);
  }
  function link(name, parent) {
    if (!name.startsWith('.')) return getModule(name);
    return getModule(resolve(dirname(parent.identifier), name.endsWith('.js') ? name : name + '.js'));
  }
  async function load(name) {
    const mod = await getModule(resolve(root, name));
    if (mod.status === 'unlinked') await mod.link(link);
    if (mod.status === 'linked') await mod.evaluate();
    return mod.namespace;
  }
  const { default: store } = await load('store/useAppStore.js');
  const get = store.getState;
  const direct = { id: 11, type: 'direct', other_user_id: 2, is_online: false, name: 'Диалог', has_unread: false };
  const group = { id: 22, type: 'group', name: 'Группа', has_unread: false };
  get().setToken('test-token');
  get().setMe({ id: 1 });
  get().setChats([direct, group]);
  async function connect(t) {
    const { useWebSocket } = await load('hooks/useWebSocket.js');
    useWebSocket();
    const cleanups = effects.map(fn => fn());
    t.after(() => cleanups.forEach(fn => fn?.()));
    await tick();
    assert.equal(sockets.length, 1, 'Expected one WebSocket');
    return sockets[0];
  }
  return { get, direct, group, calls, notifications, load, connect, storage };
}

for (const type of ['direct', 'group']) {
  test('Открытый чат ' + type + ' показывает new_message ровно один раз', async t => {
    const env = await setup();
    const chat = env[type];
    env.get().setCurrentChat(chat);
    const ws = await env.connect(t);
    const msg = { type: 'new_message', id: 77, sender_id: 2, chat_id: chat.id,
      content: 'Привет', created_at: '2026-01-11T12:00:00Z' };
    ws.receive(msg);
    ws.receive(msg);
    const state = env.get();
    assert.equal(state.messages.length, 1);
    assert.equal(state.messages[0].id, msg.id);
    assert.equal(state.chats.find(c => c.id === chat.id).has_unread, false);
    assert.equal(env.notifications.length, 0);
  });
}

test('Вложение из A не попадает в редактор B', async () => {
  const { get, group, direct } = await setup();
  get().setCurrentChat(group);
  get().setPendingMedia({ id: 55, url: 'local.jpg' });
  get().setCurrentChat(direct);
  assert.equal(get().pendingMedia, null);
});

test('При смене чата прежний адресат цитаты сбрасывается', async () => {
  const { get, group, direct } = await setup();
  get().setCurrentChat(group);
  get().setReplyTo({ id: 44, content: 'Текст из A' });
  get().setCurrentChat(direct);
  assert.equal(get().replyTo, null);
});

test('После 401 на логине клиент не вызывает refresh и не меняет сессию', async () => {
  const env = await setup(url => url === '/auth/refresh'
    ? Response.json({ access_token: 'old-session' })
    : Response.json({ detail: 'Invalid credentials' }, { status: 401 }));
  env.get().logout();
  env.calls.length = 0;
  const { login } = await env.load('services/auth.js');
  await assert.rejects(login('test', 'invalid'));
  assert.deepEqual(env.calls.map(c => c.url), ['/auth/login']);
  assert.equal(env.get().token, null);
});

test('Обычный защищённый запрос один раз повторяется после успешного refresh', async () => {
  const env = await setup((url, opts) => {
    if (url === '/auth/refresh') return Response.json({ access_token: mockToken('1', 'a', 2) });
    return new Headers(opts.headers).get('authorization') === 'Bearer ' + mockToken('1', 'a', 2)
      ? Response.json({ id: 1 }) : Response.json({}, { status: 401 });
  });
  const { api } = await env.load('services/api.js');
  env.get().setToken(mockToken('1', 'a'));
  assert.equal((await api('/users/me')).id, 1);
  assert.deepEqual(env.calls.map(c => c.url), ['/users/me', '/auth/refresh', '/users/me']);
});

test('При подключении contacts_online обновляет статус собеседника', async t => {
  const env = await setup();
  const ws = await env.connect(t);
  ws.receive({ type: 'contacts_online', user_ids: [2] });
  assert.equal(env.get().chats.find(c => c.id === env.direct.id).is_online, true);
});

test('Аватар отправляется на существующий маршрут в поле file', async () => {
  const env = await setup(() => Response.json({ id: 1, url: '/media/avatars/users/test.jpg' }));
  const { uploadAvatar } = await env.load('services/api.js');
  await uploadAvatar(new File(['stub'], 'test.jpg', { type: 'image/jpeg' }));
  assert.equal(env.calls.length, 1);
  const { url, opts } = env.calls[0];
  assert.equal(url, '/users/me/avatar');
  assert.equal(opts.method, 'POST');
  assert.equal(opts.body.get('file')?.name, 'test.jpg');
});

test('Поздний ответ истории A не меняет историю и курсор B', async () => {
  const { get, direct, group } = await setup();
  // Сопоставление прежней и новой сигнатур записи истории.
  const start = chat => {
    get().setCurrentChat(chat);
    const { chatVersion, mergeHistory, setMessages } = get();
    return (msg, cursor) => mergeHistory
      ? mergeHistory(chatVersion, [msg], cursor)
      : setMessages([msg], cursor);
  };
  const finishA = start(group);
  const finishB = start(direct);
  finishB({ id: 2, content: 'B' }, null);
  finishA({ id: 1, content: 'A' }, 44);
  assert.equal(get().messages[0].content, 'B');
  assert.equal(get().nextCursor, null);
});

test('Запоздалая история не затирает сообщение из WebSocket', async () => {
  const { get, direct } = await setup();
  get().setCurrentChat(direct);
  const { chatVersion, mergeHistory, setMessages } = get();
  get().addMessage({ id: 2 });
  if (mergeHistory) mergeHistory(chatVersion, [{ id: 1 }], null);
  else setMessages([{ id: 1 }], null);
  assert.deepEqual(Array.from(get().messages, m => m.id), [1, 2]);
});

test('Загрузка из A завершилась в B и не поменяла его вложение', async () => {
  const pending = Promise.withResolvers();
  const env = await setup(() => pending.promise);
  env.get().setCurrentChat(env.group);
  const { useMediaUpload } = await env.load('hooks/useMediaUpload.js');
  const upload = useMediaUpload().handleFile(new File(['A'], 'a.png', { type: 'image/png' }));
  await tick();
  assert.equal(env.calls[0].url, '/media/upload');
  env.get().setCurrentChat(env.direct);
  env.get().setPendingMedia({ id: 22 });
  pending.resolve(Response.json({ id: 11, url: 'a.png' }));
  await upload;
  assert.equal(env.get().pendingMedia.id, 22);
});

test('Завершившийся после выхода refresh не восстанавливает токен', async () => {
  const pending = Promise.withResolvers();
  const env = await setup(url => url === '/auth/refresh'
    ? pending.promise : Response.json({}, { status: 401 }));
  const { api } = await env.load('services/api.js');
  const request = api('/users/me');
  await tick();
  assert.equal(env.calls[1].url, '/auth/refresh');
  env.get().logout();
  pending.resolve(Response.json({ access_token: 'old-session' }));
  await assert.rejects(request);
  assert.equal(env.get().token, null);
});

test('Явный выход вызывает POST /auth/logout с cookie', async () => {
  const env = await setup(() => new Response(null, { status: 204 }));
  const { logoutSession } = await env.load('services/api.js');
  if (logoutSession) await logoutSession();
  else env.get().logout();
  assert.equal(env.get().token, null);
  assert.equal(env.calls.length, 1);
  assert.equal(env.calls[0].url, '/auth/logout');
  assert.equal(env.calls[0].opts.method, 'POST');
  assert.equal(env.calls[0].opts.credentials, 'include');
});

test('Удаление скрывает цитату, черновик ответа и запоздавший оригинал', async t => {
  const env = await setup();
  env.get().setCurrentChat(env.group);
  const ws = await env.connect(t);
  const original = { id: 21, content: 'скрыть', media_url: '/media/a.jpg' };
  const reply = { id: 22, reply_to: original };
  env.get().setReplyTo(original);
  env.get().addMessage(original);
  env.get().addMessage(reply);
  ws.receive({type: 'message_deleted', chat_id: env.group.id, message_id: 21});
  env.get().mergeHistory(env.get().chatVersion, [original, { ...reply, id: 23 }], null);
  assert.equal(env.get().replyTo, null);
  assert.equal(env.get().messages.length, 2);
  assert.ok(env.get().messages.every(m => !m.reply_to && m.id !== 21));
});

test('Синхронизация после обрыва удаляет старые данные и сохраняет новые события', async () => {
  const env = await setup();
  env.get().setCurrentChat(env.direct);
  env.get().addMessage({ id: 2, content: 'удалено офлайн' });
  env.get().addMessage({ id: 3, content: 'старый текст' });
  const state = env.get();
  state.addMessage({ id: 4, content: 'сокет' });
  state.syncHistory(state.chatVersion, state.messages, [{ id: 3, content: 'после правки' }], null);
  assert.deepEqual(Array.from(env.get().messages, m => m.content), ['после правки', 'сокет']);
});

test('Медиа передаётся как Blob с заголовком Authorization', async () => {
  const env = await setup(() => new Response(new Blob(['test'], { type: 'image/png' })));
  const { api } = await env.load('services/api.js');
  const data = await api('/media/test.png');
  assert.equal(data.type, 'image/png');
  assert.equal(env.calls[0].opts.headers.Authorization, 'Bearer test-token');
  assert.equal(env.calls[0].url, '/media/test.png');
  assert.equal(env.calls[0].wireUrl, 'https://messenger.test/api/v1/media/test.png');
});

test('Собственное сообщение с другого устройства появляется один раз', async t => {
  const env = await setup();
  env.get().setCurrentChat(env.group);
  const ws = await env.connect(t);
  const msg = { type: 'new_message', sender_id: 1, chat_id: env.group.id, id: 90, content: 'привет' };
  ws.receive(msg);
  env.get().addMessage(msg);
  assert.equal(env.get().messages.length, 1);
  assert.equal(env.notifications.length, 0);
});

test('Отложенные события не затирают превью и не снимают новый индикатор', async t => {
  const { get, group, connect, notifications } = await setup();
  const ws = await connect(t);
  const event = { type: 'new_message', sender_id: 2, chat_id: group.id };
  const chat = () => get().chats.find(c => c.id === group.id);
  ws.receive({ ...event, id: 8, content: 'свежее' });
  ws.receive({ ...event, id: 7, content: 'старое' });
  get().updateChatLastMessage(group.id, 'ответ HTTP', undefined, 6, 1);
  ws.receive({ type: 'chat_read', chat_id: group.id, message_id: 7 });
  assert.equal(chat().last_message, 'свежее');
  assert.equal(chat().has_unread, true);
  ws.receive({ type: 'chat_read', chat_id: group.id, message_id: 8 });
  ws.receive({ ...event, id: 8, content: 'дубль' });
  assert.equal(chat().has_unread, false);
  assert.equal(notifications.length, 1);
});

test('После восстановления связи даже пустой чат догружается с цитатами', async t => {
  const env = await setup(url => {
    if (url === '/chats/') return Response.json({ chats: [env.group] });
    if (url === '/chats/22/messages?scope=timeline&mark_read=false') return Response.json({
      messages: [{ id: 3, content: 'ответ', reply_to: { id: 1, content: 'источник' } }],
      next_cursor: null,
    });
    throw new Error(url);
  });
  env.get().setCurrentChat(env.group);
  const ws = await env.connect(t);
  ws.receive({ type: 'resync_required' });
  ws.receive({ type: 'new_message', id: 3, sender_id: 2, chat_id: 22, replay: true });
  ws.receive({ type: 'new_message', id: 4, sender_id: 2, chat_id: 22, content: 'сокет' });
  await tick();
  assert.deepEqual(Array.from(env.get().messages, m => m.id), [3, 4]);
  assert.equal(env.get().messages[0].reply_to?.content, 'источник');
  assert.equal(env.get().messages[1].content, 'сокет');
  assert.equal(env.get().chats.find(c => c.id === 22).last_message_id, 4);
});

test('Открытие и фоновая загрузка чата не подтверждают прочтение', async () => {
  const env = await setup(() => Response.json({ messages: [], next_cursor: null }));
  const state = env.get();
  state.setChatUnread(env.group.id, true);
  state.setCurrentChat(env.group);
  const { getTimeline } = await env.load('services/messages.js');
  await getTimeline(env.group.id);
  await getTimeline(env.direct.id);
  assert.equal(env.get().chats.find(c => c.id === env.group.id).has_unread, true);
  assert.ok(env.calls.every(c => c.url.endsWith('?scope=timeline&mark_read=false')));
});

test('Удаление чата и выход сбрасывают черновики и очередь ошибок', async () => {
  const { get, group, direct } = await setup();
  const state = get();
  for (const chat of [group, direct]) {
    state.saveDraft(chat.id, chat.name, state.sessionVersion);
    state.queueFailed(chat.id, { content: chat.name }, state.sessionVersion);
  }
  state.setChats([direct]);
  assert.equal(get().failedSends[group.id], undefined);
  assert.equal(get().drafts[group.id], undefined);
  assert.equal(get().drafts[direct.id], direct.name);
  state.logout();
  state.setChats([direct]);
  state.saveDraft(direct.id, 'старый текст', state.sessionVersion);
  state.queueFailed(direct.id, { content: 'старый текст' }, state.sessionVersion);
  assert.equal(Object.keys(get().drafts).length, 0);
  assert.equal(Object.keys(get().failedSends).length, 0);
});

test('Refresh чужой сессии не повторяет POST под другим аккаунтом', async () => {
  const env = await setup(url => url === '/auth/refresh'
    ? Response.json({ access_token: mockToken('2', 'b') })
    : Response.json({}, { status: 401 }));
  env.get().setToken(mockToken('1', 'a'));
  const { api } = await env.load('services/api.js');
  await assert.rejects(api('/chats/11/messages', 'POST', { content: 'тест' }), /сессия/);
  assert.deepEqual(env.calls.map(c => c.url), ['/chats/11/messages', '/auth/refresh']);
  assert.equal(env.get().token, null);
});

test('Старая вкладка не удаляет новую сессию и не отправляет сообщения', async () => {
  const env = await setup();
  env.get().setToken(mockToken('1', 'a'));
  const next = mockToken('2', 'b');
  env.storage.set('msng_token', next);
  const { api } = await env.load('services/api.js');
  await assert.rejects(api('/chats/11/messages', 'POST', { content: 'тест' }), /Сессия/);
  assert.equal(env.calls.length, 0);
  assert.equal(env.get().token, null);
  assert.equal(env.storage.get('msng_token'), next);
});

test('Обновление того же сеанса в другой вкладке сохраняет черновики', async () => {
  const env = await setup();
  env.get().setToken(mockToken('1', 'a'));
  env.get().saveDraft(11, 'текст', env.get().sessionVersion);
  env.storage.set('msng_token', mockToken('1', 'a', 2));
  env.get().syncSession();
  assert.equal(env.get().token, mockToken('1', 'a', 2));
  assert.equal(env.get().drafts[11], 'текст');
});

test('Повторное нажатие после ошибки сохраняет ключ до изменения текста, вложения или цитаты', async () => {
  const env = await setup();
  const { newRequest } = await env.load('services/sendMessage.js');
  const original = newRequest('hello', 7, 8);
  assert.equal(newRequest('hello', 7, 8, original).client_id, original.client_id);
  for (const [text, media, reply] of [['edited',7,8], ['hello',9,8], ['hello',7,10]]) {
    assert.notEqual(newRequest(text, media, reply, original).client_id, original.client_id);
  }
  assert.notEqual(newRequest('hello',7,8).client_id, original.client_id);
});

test('Запрос с потерянным ответом повторяется только с исходным ключом', async () => {
  let n = 0;
  const env = await setup(() => ++n === 1 ? Response.json({}, {status: 504}) : Response.json({ id: 8 }));
  const { postMessage } = await env.load('services/sendMessage.js');
  const response = await postMessage(22, 'hello', 2, 4);
  assert.equal(response.id, 8);
  assert.equal(env.calls.length, 2);
  assert.equal(env.calls[0].opts.body, env.calls[1].opts.body);
  assert.ok(JSON.parse(env.calls[0].opts.body).client_id);
});

test('Повтор отменяется при выходе, в том числе во время паузы', async () => {
  const env = await setup(() => Response.json({}, {status: 503}));
  const { postMessage } = await env.load('services/sendMessage.js');
  const operation = postMessage(22, 'hello');
  await tick();
  env.get().logout();
  env.get().setToken('other-user');
  await assert.rejects(operation);
  assert.equal(env.calls.length, 1);
});

test('Получение пропущенных страниц с фиксированной верхней границей сохраняет события в процессе', async () => {
  const env = await setup(url => {
    if (url === '/chats/22/changes?after=10') {
      env.get().addMessage({ id: 4, content: 'live', change_version: 14 });
      return Response.json({ messages:[{ id: 2, content: 'edit', change_version: 11 }],
        deleted_ids: [1], sync_cursor: 12, through: 13, has_more: true });
    }
    if (url === '/chats/22/changes?after=12&through=13') {
      return Response.json({ messages:[{ id: 3, content: 'new', change_version: 13 }],
        deleted_ids: [], sync_cursor: 13, through: 13, has_more: false });
    }
    throw new Error(url);
  });
  env.get().setCurrentChat(env.group);
  const state = env.get();
  state.mergeHistory(state.chatVersion, [{ id: 1 }, { id: 2, content: 'old' }], null, 10);
  const { createSync } = await env.load('realtime/sync.js');
  const sync = createSync();
  try { await sync.restoreHistory(); } finally { sync.close(); }
  assert.equal(env.get().syncCursor, 13);
  assert.deepEqual(Array.from(env.get().messages, m => m.content), ['edit', 'new', 'live']);
  assert.ok(env.get().deletedIds.has(1));
});

test('Старая порция изменений не воскрешает цитату и не переносится в другой чат', async () => {
  const env = await setup();
  env.get().setCurrentChat(env.group);
  const state = env.get();
  state.mergeHistory(state.chatVersion, [{ id: 80, reply_to: {id: 4, content:'secret'} }], 80, 9);
  const delta = {messages:[{ id: 5, content: 'older', change_version: 10 }],deleted_ids:[4],sync_cursor:11};
  state.applyChanges(state.chatVersion,9,delta);
  assert.equal(env.get().messages.length,1);
  assert.equal(env.get().messages[0].reply_to,null);
  state.setCurrentChat(env.direct);
  state.applyChanges(state.chatVersion,11,delta);
  assert.equal(env.get().messages.length,0);
  assert.equal(env.get().syncCursor,null);
});

test('Размер окна ограничен, добавление предыдущей страницы сохраняет якорь среди 10 000 строк', async () => {
  const env = await setup();
  const { layoutRows, anchorAt, windowFor } = await env.load('components/ChatWindow/MessageList/historyLayout.js');
  const rows = Array.from({length:10000}, (_,i) => ({ message:{ id:i+1 }, day:i%40===0 ? 'day' : null }));
  const heights = new Map(rows.map(({message:{id}}) => [id, 48 + id % 120]));
  const first = layoutRows(rows.slice(50), heights, true);
  const anchor = anchorAt(first, 41347);
  const next = layoutRows(rows, heights, false);
  const view = windowFor(next, anchor, 750);
  const after = anchorAt(next, view.top);
  assert.equal(after.id, anchor.id);
  assert.equal(after.delta, anchor.delta);
  assert.ok(view.end - view.first < 60 && view.before > 0 && view.after > 0);
  assert.equal(windowFor(next, null, 750).end, 10000);
});

test('Прочтение не откатывается после задержанного WS и старого ответа /chats/', async t => {
  const { get, connect, direct } = await setup();
  const socket = await connect(t);
  const old = { ...direct, peer_read_through: 2, read_through: 3,
    last_message_id: 24, last_incoming_id: 19, has_unread: true };
  get().setChats([old]);
  socket.receive({ type: 'messages_read', chat_id: direct.id, message_id: 24 });
  socket.receive({ type: 'messages_read', chat_id: direct.id, message_id: 13 });
  socket.receive({ type: 'chat_read', chat_id: direct.id, message_id: 19 });
  get().setChats([old]);
  assert.equal(get().chats[0].peer_read_through, 24);
  assert.equal(get().readThrough[direct.id], 19);
  assert.equal(get().chats[0].has_unread, false);
  get().setChats([{ ...old, last_message_id: 25, last_incoming_id: 25 }]);
  assert.equal(get().chats[0].has_unread, true);
});

test('Новый статус WS имеет приоритет над уже отправленным HTTP-запросом', async () => {
  const { get, direct } = await setup();
  const before = get().onlineIds;
  get().updateChatOnline(direct.other_user_id, true);
  get().setChats([direct], before);
  assert.equal(get().chats[0].is_online, true);
  get().setChats([direct], get().onlineIds);
  assert.equal(get().chats[0].is_online, false);
});

test('Повторный выбор диалога перемещает список без сброса истории', async () => {
  const { get, direct } = await setup();
  get().setCurrentChat(direct);
  get().addMessage({ id: 123, content: 'тест' });
  const { chatVersion, tailRequest } = get();
  get().setCurrentChat(direct);
  assert.equal(get().chatVersion, chatVersion);
  assert.equal(get().tailRequest, tailRequest + 1);
  assert.equal(get().messages[0].id, 123);
});

test('Язык сохраняется и не меняет имя собеседника при подстановке', async () => {
  const { load, storage } = await setup();
  const { tr, languageKey, setLanguage } = await load('i18n.js');
  assert.equal(tr('Чаты'), 'Чаты');
  setLanguage('en');
  assert.equal(storage.get(languageKey), 'en');
  assert.equal(tr('Чаты'), 'Chats');
  assert.equal(tr('Заблокировать {}?', 'Чаты'), 'Block Чаты?');
  setLanguage('unsupported');
  assert.equal(tr('Чаты'), 'Чаты');
});


test('API v1 base normalizes the configured server URL without duplicating version', async () => {
  const env = await setup();
  const { API_BASE, resolveApiBase } = await env.load('config.js');
  assert.equal(API_BASE(), 'https://messenger.test/api/v1');
  assert.equal(resolveApiBase('https://unused.test', 'https://custom.test/'), 'https://custom.test/api/v1');
  assert.equal(resolveApiBase('https://unused.test', 'https://custom.test/api/v1/'), 'https://custom.test/api/v1');
});

// Private media objects must survive a virtual row's unmount/remount without
// crossing session boundaries or growing an unbounded inactive cache.
const { createPrivateImageCache } = await import('../frontend/src/services/privateImageCache.js');

function imageCache(t, options = {}) {
  const requests = [], revoked = [];
  let next = 0;
  const cache = createPrivateImageCache({
    load: async (path, signal) => {
      requests.push({ path, signal });
      return new Blob(['image'], { type: 'image/png' });
    },
    createUrl: () => `blob:mock/${++next}`,
    revokeUrl: url => revoked.push(url),
    ...options,
  });
  t.after(() => cache.clear());
  return { cache, requests, revoked };
}

test('Private media: scroll remount and concurrent consumers do not refetch', async t => {
  const { cache, requests, revoked } = imageCache(t);
  const first = cache.acquire('/media/picture.png', 1);
  const second = cache.acquire('/media/picture.png', 1);
  const url = await first.promise;
  assert.equal(await second.promise, url);
  assert.equal(requests.length, 1);
  first.release(); second.release();
  assert.equal(cache.peek('/media/picture.png', 1), url);
  const remount = cache.acquire('/media/picture.png', 1);
  assert.equal(await remount.promise, url);
  assert.equal(requests.length, 1);
  assert.deepEqual(revoked, []);
  remount.release();
});

test('Private media: logout revokes active and idle URLs; next session must authenticate again', async t => {
  const { cache, requests, revoked } = imageCache(t);
  const a = cache.acquire('/media/a.png', 1);
  const b = cache.acquire('/media/b.png', 1);
  const old = await a.promise;
  const idle = await b.promise;
  b.release();
  assert.equal(cache.peek('/media/a.png', 2), null);
  cache.clear();
  assert.deepEqual(revoked.sort(), [old, idle].sort());
  assert.equal(cache.peek('/media/a.png', 1), null);
  const fresh = cache.acquire('/media/a.png', 2);
  assert.notEqual(await fresh.promise, old);
  assert.equal(requests.length, 3);
  a.release(); fresh.release();
});

test('Private media: late image response after logout cannot create a Blob URL', async t => {
  let respond;
  let signal;
  const { cache, revoked } = imageCache(t, {
    load: (_path, requestSignal) => {
      signal = requestSignal;
      return new Promise(resolve => { respond = resolve; });
    },
  });
  const request = cache.acquire('/media/late.png', 1);
  await tick();
  cache.clear();
  assert.equal(signal.aborted, true);
  respond(new Blob(['late'], { type: 'image/png' }));
  await assert.rejects(request.promise);
  assert.equal(cache.peek('/media/late.png', 1), null);
  assert.deepEqual(revoked, []);
  request.release();
});

test('Private media: idle byte budget evicts unused entries, never visible images', async t => {
  const { cache, revoked } = imageCache(t, { maxIdleBytes: 6, maxIdleEntries: 10 });
  const visible = cache.acquire('/media/visible.png', 1);
  const a = cache.acquire('/media/a.png', 1);
  const b = cache.acquire('/media/b.png', 1);
  const [visibleUrl, aUrl, bUrl] = await Promise.all([visible.promise, a.promise, b.promise]);
  a.release(); b.release();
  assert.deepEqual(revoked, [aUrl]);
  assert.equal(cache.peek('/media/a.png', 1), null);
  assert.equal(cache.peek('/media/b.png', 1), bUrl);
  assert.equal(cache.peek('/media/visible.png', 1), visibleUrl);
  visible.release();
});

test('Private media: failed load retries and abandoned in-flight requests are aborted', async t => {
  let attempts = 0;
  let abandonedSignal;
  const { cache } = imageCache(t, {
    pendingGraceMs: 1,
    load: async (path, signal) => {
      if (path === '/media/abandon.png') {
        abandonedSignal = signal;
        return new Promise((_, reject) => signal.addEventListener('abort', () => reject(new Error('aborted'))));
      }
      if (++attempts === 1) throw new Error('offline');
      return new Blob(['image'], { type: 'image/png' });
    },
  });
  const failed = cache.acquire('/media/retry.png', 1);
  await assert.rejects(failed.promise); failed.release();
  const retry = cache.acquire('/media/retry.png', 1);
  assert.ok(await retry.promise); retry.release();
  const abandoned = cache.acquire('/media/abandon.png', 1);
  await tick(); abandoned.release();
  await assert.rejects(abandoned.promise);
  assert.equal(abandonedSignal.aborted, true);
});

test('Private media: an idle URL expires even without further scrolling', async t => {
  const { cache, revoked } = imageCache(t, { idleMs: 5 });
  const ref = cache.acquire('/media/expiry.png', 1);
  const url = await ref.promise;
  ref.release();
  await new Promise(resolve => setTimeout(resolve, 25));
  assert.equal(cache.peek('/media/expiry.png', 1), null);
  assert.deepEqual(revoked, [url]);
});

test('API v1 error exposes a machine code without breaking legacy error display', async () => {
  const env = await setup(() => Response.json({
    error: { code: 'conflict', message: 'Conflict' }, detail: 'Позднее изменение',
  }, { status: 409 }));
  const { api } = await env.load('services/api.js');
  await assert.rejects(api('/chats/11/messages'), err => {
    assert.equal(err.status, 409);
    assert.equal(err.code, 'conflict');
    assert.equal(err.message, 'Позднее изменение');
    return true;
  });
});


test('Channel service uses v1 membership and ownership routes without changing chat IDs', async () => {
  const env = await setup((url, opts) => opts.method === 'DELETE' ? new Response(null, {status:204}) : Response.json({id:42}));
  const {listChannels,createChannel,joinChannel,leaveChannel,transferChannelOwnership,validChannelSlug} = await env.load('services/channels.js');
  assert.equal(validChannelSlug('team-chat'), true);
  assert.equal(validChannelSlug('A/B'), false);
  assert.equal(validChannelSlug('xx'), false);
  await listChannels(42);
  await createChannel({name:' Team ',slug:'team-chat',visibility:'private',description:' Desc '});
  await joinChannel(42);
  await leaveChannel(42);
  await transferChannelOwnership(42, 3);
  assert.deepEqual(env.calls.map(c => [c.url,c.opts.method]), [
    ['/channels/?limit=50&cursor=42','GET'], ['/channels/','POST'], ['/channels/42/join','POST'],
    ['/channels/42/membership','DELETE'], ['/channels/42/ownership','PATCH']
  ]);
  assert.deepEqual(JSON.parse(env.calls[1].opts.body), {name:'Team',slug:'team-chat',visibility:'private',description:'Desc'});
  assert.deepEqual(JSON.parse(env.calls[4].opts.body), {user_id:3});
});

test('Thread replies update the chat checkpoint but never enter the timeline', async () => {
  const env = await setup();
  const state = env.get();
  state.setCurrentChat(env.group);
  const version = env.get().chatVersion;
  state.mergeHistory(version, [{id:10,content:'root',change_version:1}], null, 1);
  state.addMessage({id:11,thread_root_id:10,content:'reply',change_version:2});
  state.updateThreadCount(10,1,3);
  state.updateThreadCount(10,9,2); // delayed event must not undo newer count
  assert.deepEqual(Array.from(env.get().messages, m => m.id), [10]);
  assert.equal(env.get().messages[0].thread_reply_count,1);
  state.applyChanges(version,1,{messages:[{id:10,content:'root',change_version:5,thread_reply_count:2},{id:12,content:'second reply',change_version:4,thread_root_id:10}],deleted_ids:[],sync_cursor:5});
  assert.deepEqual(Array.from(env.get().messages, m => m.id), [10]);
  assert.equal(env.get().messages[0].thread_reply_count,2);
  assert.equal(env.get().syncCursor,5);
  state.updateThreadCount(10,1,4);
  assert.equal(env.get().messages[0].thread_reply_count,2);
  state.mergeHistory(version,[{id:11,thread_root_id:10,content:'late page reply',change_version:2}],null);
  assert.equal(env.get().messages.length,1);
});

test('Thread drafts are isolated by root and cleared on logout', async () => {
  const env = await setup();
  const s = env.get();
  s.saveThreadDraft('22:10',{content:'draft A'},s.sessionVersion);
  s.saveThreadDraft('22:11',{content:'draft B'},s.sessionVersion);
  assert.equal(env.get().threadDrafts['22:10'].content,'draft A');
  assert.equal(env.get().threadDrafts['22:11'].content,'draft B');
  s.logout();
  s.saveThreadDraft('22:10',{content:'stale'},s.sessionVersion);
  assert.equal(Object.keys(env.get().threadDrafts).length,0);
});

test('Thread requests preserve the root in idempotency keys and API routes', async () => {
  const env = await setup(() => Response.json({id:99}));
  const {newRequest,postMessage} = await env.load('services/sendMessage.js');
  const {listThreads,getThread} = await env.load('services/threads.js');
  const a = newRequest('reply',null,null,null,10);
  assert.equal(newRequest('reply',null,null,a,10).client_id,a.client_id);
  assert.notEqual(newRequest('reply',null,null,a,11).client_id,a.client_id);
  await postMessage(22,'reply',null,null,a.client_id,10);
  await listThreads(22,5);
  await getThread(22,10,7);
  assert.deepEqual(JSON.parse(env.calls[0].opts.body), {content:'reply',media_id:null,reply_to_id:null,client_id:a.client_id,thread_root_id:10});
  assert.equal(env.calls[1].url,'/chats/22/threads/?limit=50&cursor=5');
  assert.equal(env.calls[2].url,'/chats/22/threads/10/messages?limit=50&cursor=7');
});


test('Main and thread reactions share correct add/remove behavior', async () => {
  const env = await setup((url, opts) => opts.method === 'DELETE' ? new Response(null,{status:204}) : Response.json({ok:true}));
  const {toggleReaction,groupReactions} = await env.load('services/reactions.js');
  const existing = [{emoji:'❤️',user_id:2}];
  await toggleReaction(22,99,'❤️',existing,1);
  await toggleReaction(22,99,'❤️',[...existing,{emoji:'❤️',user_id:1}],1);
  await toggleReaction(22,99,':cat:',[{emoji:':cat:',user_id:1}],1);
  assert.deepEqual(env.calls.map(c=>[c.url,c.opts.method]),[
    ['/chats/22/messages/99/reactions','POST'],
    ['/chats/22/messages/99/reactions/'+encodeURIComponent('❤️'),'DELETE'],
    ['/chats/22/messages/99/reactions/'+encodeURIComponent(':cat:'),'DELETE']
  ]);
  const groups = groupReactions([...existing,{emoji:'❤️',user_id:1}],1);
  assert.equal(groups[0].mine,true);
  assert.equal(groups[0].count,2);
});

test('Mention autocomplete works at the caret and ignores email addresses', async () => {
  const env = await setup(() => Response.json([{user_id:2,username:'John Doe',token:'@{John Doe}'}]));
  const {findMentionQuery,insertMention,mentionSuggestions} = await env.load('services/mentions.js');
  const value = 'Hello @jo and tail';
  const match = findMentionQuery(value,9);
  assert.equal(match.query,'jo');
  assert.equal(insertMention(value,match,'@{John Doe}').value,'Hello @{John Doe} and tail');
  assert.equal(findMentionQuery('mail foo@bar',12),null);
  assert.equal(findMentionQuery('@{John D',8).query,'John D');
  await mentionSuggestions(22,'jo');
  assert.equal(env.calls[0].url,'/chats/22/mentionable?q=jo&limit=20');
});

test('Mention inbox refreshes from live mention and handles navigation requests', async t => {
  const env = await setup();
  const state = env.get();
  const ws = await env.connect(t);
  const before = state.mentionRevision;
  ws.receive({type:'new_message',chat_id:22,id:80,sender_id:2,content:'@me',mentions:[{user_id:1,username:'me'}]});
  assert.equal(env.get().mentionRevision,before+1);
  state.setCurrentChat(env.group);
  state.requestMessageJump(22,80,null);
  const jump = env.get().messageJump;
  assert.equal(jump.messageId,80);
  state.requestMessageJump(22,81,70);
  state.clearMessageJump(jump.nonce);
  assert.equal(env.get().messageJump.threadRootId,70);
});

test('Unrelated timeline messages and clean sync pages do not reload active threads', async () => {
  const env = await setup();
  env.get().setCurrentChat(env.group);
  const state = env.get();
  state.mergeHistory(state.chatVersion,[{id:1,content:'root',change_version:1}],null,1);
  const revision = env.get().threadRevision;
  state.addMessage({id:2,content:'normal timeline message',change_version:2});
  assert.equal(env.get().threadRevision,revision);
  state.applyChanges(state.chatVersion,1,{messages:[{id:2,content:'normal timeline message',change_version:2}],deleted_ids:[],sync_cursor:2});
  assert.equal(env.get().threadRevision,revision);
  state.addMessage({id:3,thread_root_id:1,change_version:3,media_url:'/media/file.bin',attachment:{name:'file.txt'}});
  assert.equal(env.get().threadRevision,revision);
  assert.equal(env.get().threadRootRevisions.get(1),1);
  assert.equal(env.get().threadRootRevisions.get(99),undefined);
  assert.equal(env.get().threadDirectoryRevision,1);
  const gallery = env.get().galleryVersion;
  state.addMessage({id:4,thread_root_id:99,media_url:'/media/picture.jpg',change_version:4});
  assert.equal(env.get().threadRootRevisions.get(1),1);
  assert.equal(env.get().threadRootRevisions.get(99),1);
  assert.equal(env.get().galleryVersion,gallery+1);
});

test('Emoji list is session-scoped, deduplicated and invalidated by a mutation', async () => {
  let seq=0;
  const env = await setup(url => {
    assert.equal(url,'/emojis/');
    return Response.json({emojis:[{id:++seq,shortcode:'sticker'}]});
  });
  const {refreshCustomEmojis} = await env.load('services/customEmojis.js');
  const results = await Promise.all([refreshCustomEmojis(),refreshCustomEmojis(),refreshCustomEmojis()]);
  assert.equal(env.calls.length,1);
  assert.ok(results.every(items=>items[0].id===1));
  assert.equal(env.get().customEmojis[0].id,1);
  await refreshCustomEmojis();
  assert.equal(env.calls.length,1);
  await refreshCustomEmojis(true);
  assert.equal(env.calls.length,2);
  assert.equal(env.get().customEmojis[0].id,2);
  env.get().logout();
  assert.equal((await refreshCustomEmojis()).length,0);
  assert.equal(env.get().customEmojis.length,0);
});

test('Закрытие диалога меняет лишь его личную видимость и сохраняет черновик', async () => {
  const env = await setup((url, opts) => {
    if (url === '/chats/11/visibility') {
      assert.equal(opts.method, 'PATCH');
      assert.deepEqual(JSON.parse(opts.body), { hidden: true });
      return new Response(null, {status: 204});
    }
    if (url === '/chats/') return Response.json({ chats: [{id:11, hidden:true, last_message_id:10}] });
    throw new Error(url);
  });
  env.get().setCurrentChat(env.direct);
  env.get().saveDraft(11, 'my draft', env.get().sessionVersion);
  const { setDirectChatHidden } = await env.load('services/chats.js');
  await setDirectChatHidden(11, true);
  assert.equal(env.get().chats.find(c => c.id === 11).hidden, true);
  assert.equal(env.get().currentChat.hidden, true);
  assert.equal(env.get().chats.find(c => c.id === 22).hidden, undefined);
  assert.equal(env.get().drafts[11], 'my draft');
});

test('Запоздалый ответ о закрытии не скрывает диалог с более новым сообщением', async () => {
  let reply;
  const env = await setup(url => {
    if (url === '/chats/11/visibility') return new Response(null, {status:204});
    if (url === '/chats/') return new Promise(resolve => { reply = resolve; });
    throw new Error(url);
  });
  const { setDirectChatHidden } = await env.load('services/chats.js');
  const closing = setDirectChatHidden(11, true);
  await tick();
  env.get().updateChatLastMessage(11, 'new message', '2026-12-25T12:00:00Z', 20, 2);
  reply(Response.json({chats:[{id:11, hidden:true, last_message_id:10}]}));
  await closing;
  assert.notEqual(env.get().chats.find(c => c.id === 11).hidden, true);
  assert.equal(env.get().chats.find(c => c.id === 11).last_message_id, 20);
});

test('Локальные черновики для разных новых собеседников не становятся чатами', async () => {
  const env = await setup();
  const draftA = { id:-2, other_user_id:2, type:'direct', draft:true, name:'A' };
  const draftB = { id:-3, other_user_id:3, type:'direct', draft:true, name:'B' };
  env.get().setCurrentChat(draftA);
  const session = env.get().sessionVersion;
  env.get().saveDraft(-2, 'draft A', session);
  env.get().setCurrentChat(draftB);
  env.get().saveDraft(-3, 'draft B', session);
  env.get().setChats([]);
  assert.equal(env.get().drafts[-2], 'draft A');
  assert.equal(env.get().drafts[-3], 'draft B');
  assert.equal(env.get().currentChat.id, -3);
  assert.equal(env.storage.get('msng_chat'), undefined);
  assert.equal(env.get().chats.length, 0);
  assert.equal(env.get().beginDirectSend(-3, session), true);
  assert.equal(env.get().beginDirectSend(-3, session), false);
  env.get().setCurrentChat(draftA);
  env.get().setCurrentChat(draftB);
  assert.equal(env.get().beginDirectSend(-3, session), false);
  env.get().finishDirectSend(-3, session);
  assert.equal(env.get().beginDirectSend(-3, session), true);
});

test('Успешная первая отправка после переключения не уводит из другого чата', async () => {
  const env = await setup();
  const draft = { id:-3, other_user_id:3, type:'direct', draft:true, name:'New' };
  env.get().setCurrentChat(draft);
  const { chatVersion, sessionVersion } = env.get();
  env.get().setCurrentChat(env.group);
  const result = {chat_id:99,id:101,content:'first',sender_id:1,created_at:'2026-12-25T12:00:00Z'};
  env.get().completeDirectDraft(draft, result, chatVersion, sessionVersion, null);
  assert.equal(env.get().currentChat.id, env.group.id);
  assert.equal(env.get().chats.find(c => c.id === 99).last_message_id, 101);
});

test('Первая отправка повторяет тот же ключ без отдельного создания контакта или чата', async () => {
  const keys = [];
  const env = await setup((url, opts) => {
    assert.equal(url, '/chats/direct/messages');
    const body = JSON.parse(opts.body);
    assert.equal(body.user_id, 3);
    keys.push(body.client_id);
    if (keys.length === 1) throw new TypeError('response lost');
    return Response.json({chat_id:99,id:101,deduplicated:true});
  });
  const { postDirectMessage } = await env.load('services/sendMessage.js');
  const result = await postDirectMessage(3, 'first', null, 'fixed-key');
  assert.equal(result.chat_id, 99);
  assert.deepEqual(keys, ['fixed-key', 'fixed-key']);
  assert.equal(env.calls.length, 2);
});

test('Стиль интерфейса сохраняется отдельно от цветовой темы и с безопасным классическим значением', async () => {
  const env = await setup();
  const { useInterfaceStyle, INTERFACE_STYLE_KEY } = await env.load('store/interfaceStyle.js');
  assert.equal(useInterfaceStyle.getState().mode, 'classic');
  env.storage.set('theme', 'dark');
  useInterfaceStyle.getState().setMode('workspace');
  assert.equal(useInterfaceStyle.getState().mode, 'workspace');
  assert.equal(env.storage.get(INTERFACE_STYLE_KEY), 'workspace');
  assert.equal(env.storage.get('theme'), 'dark');
  useInterfaceStyle.getState().setMode('invalid', false);
  assert.equal(useInterfaceStyle.getState().mode, 'classic');
  assert.equal(env.storage.get(INTERFACE_STYLE_KEY), 'workspace');
});

test('Рабочая серия начинается после смены автора, паузы больше 5 минут или полуночи', async () => {
  const env = await setup();
  const { startsSenderGroup } = await env.load('utils/chatPresentation.js');
  const message = (sender_id, date) => ({ sender_id, created_at: date.toISOString() });
  const start = new Date(2026, 11, 25, 12, 0, 0);
  const a = message(10, start);
  assert.equal(startsSenderGroup(null, a), true);
  assert.equal(startsSenderGroup(a, message(10, new Date(+start + 300000))), false);
  assert.equal(startsSenderGroup(a, message(10, new Date(+start + 300001))), true);
  assert.equal(startsSenderGroup(a, message(11, new Date(+start + 1000))), true);
  assert.equal(startsSenderGroup(message(10, new Date(2026, 11, 25, 23, 59, 0)), message(10, new Date(2026, 11, 26, 0, 1, 0))), true);
});

test('Измерение начала серии не применяется к сообщению, ставшему продолжением', async () => {
  const env = await setup();
  const { layoutRows } = await env.load('components/ChatWindow/MessageList/historyLayout.js');
  const measured = new Map([[1, {size:73,groupStart:true}]]);
  assert.equal(layoutRows([{message:{id:1},showSender:true}], measured, false, 40).offset[1], 12+73);
  assert.equal(layoutRows([{message:{id:1},showSender:false}], measured, false, 40).offset[1], 12+40);
});

test('Избранное и фильтры не дублируют чаты, не раскрывают закрытые DM и сохраняют архив отдельно', async () => {
  const env = await setup();
  const { partitionConversations } = await env.load('utils/chatListFilters.js');
  const chats = [
    {id:1,type:'direct',favorite:true},
    {id:2,type:'group',channel:{slug:'team'},favorite:true,has_unread:true},
    {id:3,type:'group',favorite:true,archived:true},
    {id:4,type:'direct',favorite:true,hidden:true,has_unread:true},
    {id:5,type:'group',has_unread:true},
  ];
  const ids = result => JSON.parse(JSON.stringify(Object.fromEntries(Object.entries(result).map(([k,v])=>[k,v.map(c=>c.id)]))));
  assert.deepEqual(ids(partitionConversations(chats)), {favorites:[1,2],active:[5],archived:[3]});
  assert.deepEqual(ids(partitionConversations(chats,'unread')), {favorites:[2],active:[5],archived:[]});
  assert.deepEqual(ids(partitionConversations(chats,'channel')), {favorites:[2],active:[],archived:[]});
  assert.deepEqual(ids(partitionConversations(chats,'archive')), {favorites:[],active:[],archived:[3]});
  assert.deepEqual(ids(partitionConversations(chats,'group')), {favorites:[],active:[5],archived:[3]});
});

test('Добавление в избранное не перезаписывает новые сообщения другого устройства', async () => {
  let reply;
  const env = await setup((url, opts) => {
    if (url === '/chats/11/favorite') {
      assert.equal(JSON.parse(opts.body).favorite,true);
      return new Response(null,{status:204});
    }
    if (url === '/chats/') return new Promise(resolve => {reply=resolve;});
    throw new Error(url);
  });
  const {setChatFavorite} = await env.load('services/chats.js');
  env.get().setCurrentChat(env.direct);
  const favorite = setChatFavorite(11,true);
  await tick();
  env.get().updateChatLastMessage(11,'new','2026-12-25T12:00:00Z',42,2);
  reply(Response.json({chats:[{id:11,favorite:true,last_message_id:10}]}));
  await favorite;
  assert.equal(env.get().currentChat.favorite,true);
  assert.equal(env.get().chats.find(c=>c.id===11).last_message_id,42);
});

test('Личная ручная отметка переживает старые квитанции и снимается только совпадающим токеном', async () => {
  const env = await setup();
  const base = {...env.direct,last_message_id:20,last_incoming_id:20,read_through:20,has_unread:true,manual_unread_token:'first'};
  env.get().setChats([base]);
  env.get().setCurrentChat(env.get().chats[0]);
  assert.equal(env.get().openedUnreadToken,'first');
  assert.equal(env.get().chats[0].has_unread,true);
  env.get().markRead(base.id,20);
  assert.equal(env.get().chats[0].has_unread,true);
  env.get().setChats([{...base,manual_unread_token:'second'}]);
  assert.equal(env.get().openedUnreadToken,'first');
  env.get().markRead(base.id,20,'first');
  assert.equal(env.get().chats[0].manual_unread_token,'second');
  assert.equal(env.get().chats[0].has_unread,true);
  env.get().setCurrentChat(env.get().chats[0]);
  assert.equal(env.get().openedUnreadToken,'second');
  env.get().markRead(base.id,20,'second');
  assert.equal(env.get().chats[0].manual_unread_token,null);
  assert.equal(env.get().chats[0].has_unread,false);
  assert.equal(env.get().readThrough[base.id],20);
});
