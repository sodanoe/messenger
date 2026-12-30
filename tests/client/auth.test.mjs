import {test} from 'node:test';
import assert from 'node:assert/strict';
import {setup, mockToken, tick} from './support.mjs';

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
  const refresh = env.calls[1].opts;
  assert.equal(refresh.method, 'POST');
  assert.equal(refresh.credentials, 'include');
  assert.equal(refresh.cache, 'no-store');
  assert.equal(new Headers(refresh.headers).has('authorization'), false);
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
  assert.equal(env.calls[0].opts.cache, 'no-store');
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

test('API v1 base normalizes the configured server URL without duplicating version', async () => {
  const env = await setup();
  const { API_BASE, resolveApiBase } = await env.load('config.js');
  assert.equal(API_BASE(), 'https://messenger.test/api/v1');
  assert.equal(resolveApiBase('https://unused.test', 'https://custom.test/'), 'https://custom.test/api/v1');
  assert.equal(resolveApiBase('https://unused.test', 'https://custom.test/api/v1/'), 'https://custom.test/api/v1');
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
