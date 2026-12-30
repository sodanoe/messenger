// Shared isolated VM and mocked network/store setup.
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

export function mockToken(sub, sid, exp = 1) {
  return 'mock.' + Buffer.from(JSON.stringify({ sub, sid, exp })).toString('base64url') + '.test';
}

export async function setup(respond, {cryptoApi = crypto,navigatorApi = undefined, windowWidth = 1280, reactApi = {}} = {}) {
  const root = resolve('frontend/src');
  const storage = new Map();
  const calls = [];
  const notifications = [];
  const toasts = [];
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
    crypto: cryptoApi, navigator:navigatorApi, atob, AbortSignal, FileReader: MockReader,
    console, Blob, FormData, File, Response, Headers, AbortController, URLSearchParams, URL, TextEncoder,
    setTimeout, clearTimeout, setInterval, clearInterval,
    WebSocket: MockSocket,
    window: { innerWidth:windowWidth, location: { origin: 'https://messenger.test' }, addEventListener() {}, removeEventListener() {} },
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
      ...reactApi,
    }],
    ['react-hot-toast', { default: Object.assign(() => {}, { error: message => toasts.push({type:'error',message}), success: message => toasts.push({type:'success',message}) }) }],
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
  return { get, direct, group, calls, notifications, toasts, load, connect, storage };
}
export {tick};
