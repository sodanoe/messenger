import {test} from 'node:test';
import assert from 'node:assert/strict';
import {setup, tick} from './support.mjs';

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

test('Загрузка из A завершилась в B и не поменяла его вложение', async () => {
  const pending = Promise.withResolvers();
  const env = await setup(url => url === "/media/policy" ? Response.json({max_upload_mb:20,max_upload_bytes:20*1024**2}) : pending.promise);
  env.get().setCurrentChat(env.group);
  const { useMediaUpload } = await env.load('hooks/useMediaUpload.js');
  const upload = useMediaUpload().handleFile(new File(['A'], 'a.png', { type: 'image/png' }));
  await tick();
  assert.deepEqual(env.calls.map(call=>call.url), ['/media/policy','/media/upload']);
  env.get().setCurrentChat(env.direct);
  env.get().setPendingMedia({ id: 22 });
  pending.resolve(Response.json({ id: 11, url: 'a.png' }));
  await upload;
  assert.equal(env.get().pendingMedia.id, 22);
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

test('Upload policy rejects an oversized file locally without clearing an existing attachment', async () => {
  const env = await setup(url => {
    assert.equal(url,'/media/policy');
    return Response.json({max_upload_mb:1,max_upload_bytes:1024**2});
  });
  env.get().setCurrentChat(env.group);
  env.get().setPendingMedia({id:42});
  const {useMediaUpload} = await env.load('hooks/useMediaUpload.js');
  await useMediaUpload().handleFile(new File([new Uint8Array(1024**2+1)],'large.txt',{type:'text/plain'}));
  assert.deepEqual(env.calls.map(call=>call.url),['/media/policy']);
  assert.equal(env.get().pendingMedia.id,42);
  assert.equal(env.get().isUploading,false);
  assert.equal(env.toasts.at(-1)?.type,"error");
  assert.match(env.toasts.at(-1)?.message,/1 MiB/);
});

test('Switching chats before the upload policy returns never sends the file', async () => {
  const policy = Promise.withResolvers();
  const env = await setup(() => policy.promise);
  env.get().setCurrentChat(env.group);
  const {useMediaUpload} = await env.load('hooks/useMediaUpload.js');
  const upload = useMediaUpload().handleFile(new File(['A'],'a.txt',{type:'text/plain'}));
  await tick();
  env.get().setCurrentChat(env.direct);
  policy.resolve(Response.json({max_upload_mb:1,max_upload_bytes:1024**2}));
  await upload;
  assert.deepEqual(env.calls.map(call=>call.url),['/media/policy']);
  assert.equal(env.get().pendingMedia,null);
});
