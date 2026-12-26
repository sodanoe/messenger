import {test} from 'node:test';
import assert from 'node:assert/strict';
import {setup, tick} from './support.mjs';

test('Аватар отправляется на существующий маршрут в поле file', async () => {
  const env = await setup(url => url === '/media/policy' ? Response.json({max_upload_mb:20,max_upload_bytes:20*1024**2}) : Response.json({ id: 1, url: '/media/avatars/users/test.jpg' }));
  const { uploadAvatar } = await env.load('services/api.js');
  await uploadAvatar(new File(['stub'], 'test.jpg', { type: 'image/jpeg' }));
  assert.equal(env.calls.length, 2);
  assert.equal(env.calls[0].url, '/media/policy');
  const { url, opts } = env.calls[1];
  assert.equal(url, '/users/me/avatar');
  assert.equal(opts.method, 'POST');
  assert.equal(opts.body.get('file')?.name, 'test.jpg');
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

const { createPrivateImageCache } = await import('../../frontend/src/services/privateImageCache.js');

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

test('SHA hint hit sends JSON only, never multipart', async () => {
  const {createHash} = await import('node:crypto');
  const bytes = 'unchanged bytes';
  const env = await setup((url, opts) => {
    if (url === '/media/policy') return Response.json({max_upload_mb:20,max_upload_bytes:20*1024**2});
    assert.equal(url, '/media/reuse');
    const data = JSON.parse(opts.body);
    assert.deepEqual(data, {kind:'file',raw_sha256:createHash('sha256').update(bytes).digest('hex'),
      raw_size:bytes.length,original_name:'file.txt'});
    return Response.json({media:{id:17,url:'/media/other.bin',size:bytes.length,original_name:'file.txt'}});
  });
  const {uploadMedia} = await env.load('services/api.js');
  const result = await uploadMedia(new File([bytes],'file.txt',{type:'text/plain'}));
  assert.equal(result.id,17);
  assert.deepEqual(env.calls.map(c=>c.url),['/media/policy','/media/reuse']);
});

test('SHA hint miss and older API fall back to verified multipart; quota errors do not', async () => {
  for (const [status, response, allow] of [[200,{media:null},true],[405,{},true],[413,{},false],[429,{},false]]) {
    const env = await setup((url,opts)=>{
      if (url === '/media/policy') return Response.json({max_upload_mb:20,max_upload_bytes:20*1024**2});
      if (url === '/media/reuse') return Response.json(response,{status});
      assert.equal(url,'/media/files');
      assert.equal(opts.body.get('file').name,'file.txt');
      return Response.json({id:9});
    });
    const {uploadMedia} = await env.load('services/api.js');
    const task = uploadMedia(new File(['same'],'file.txt',{type:'text/plain'}));
    if (allow) assert.equal((await task).id,9);
    else await assert.rejects(task);
    assert.equal(env.calls.length,allow?3:2);
  }
});

test('SHA hint cancels when chat changes during slow local read', async () => {
  const env = await setup(()=>{throw new Error('No network');});
  const {uploadMedia} = await env.load('services/api.js');
  const wait = Promise.withResolvers();
  let current = true;
  const task = uploadMedia({name:'file.txt',type:'text/plain',size:4,arrayBuffer:()=>wait.promise},
    {max_upload_mb:20,max_upload_bytes:20*1024**2},()=>current);
  current = false;
  wait.resolve(new TextEncoder().encode('test').buffer);
  await assert.rejects(task);
  assert.equal(env.calls.length,0);
});

test('Plain HTTP without SubtleCrypto uploads directly rather than blocking attachments', async () => {
  const env = await setup((url,opts)=>{
    assert.equal(url,'/media/files');
    assert.equal(opts.body.get('file').name,'file.txt');
    return Response.json({id:9});
  },{cryptoApi:{randomUUID:()=>crypto.randomUUID()}});
  const {uploadMedia} = await env.load('services/api.js');
  const media=await uploadMedia(new File(['same'],'file.txt',{type:'text/plain'}),
    {max_upload_mb:20,max_upload_bytes:20*1024**2});
  assert.equal(media.id,9);
  assert.deepEqual(env.calls.map(c=>c.url),['/media/files']);
});
