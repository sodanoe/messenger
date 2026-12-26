import {test} from 'node:test';
import assert from 'node:assert/strict';
import {setup, tick} from './support.mjs';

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

test('При подключении contacts_online обновляет статус собеседника', async t => {
  const env = await setup();
  const ws = await env.connect(t);
  ws.receive({ type: 'contacts_online', user_ids: [2] });
  assert.equal(env.get().chats.find(c => c.id === env.direct.id).is_online, true);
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

test('Полноэкранная админка сохраняет входящее непрочитанным и уведомляет', async t => {
  const env = await setup();
  env.get().setCurrentChat(env.group);
  env.get().setIsAdmin(true);
  env.get().setAdminWorkspaceOpen(true);
  const ws = await env.connect(t);
  const msg = {type:'new_message', id:107, sender_id:2, chat_id:env.group.id,
    content:'Скрытый чат', created_at:'2026-01-11T12:00:00Z'};
  ws.receive(msg);
  ws.receive(msg);
  assert.equal(env.get().messages.length,1);
  assert.equal(env.get().chats.find(c=>c.id===env.group.id).has_unread,true);
  assert.equal(env.notifications.length,1);
  env.get().setIsAdmin(false);
  assert.equal(env.get().adminWorkspaceOpen,false);
  env.get().setAdminWorkspaceOpen(true);
  assert.equal(env.get().adminWorkspaceOpen,false);
});

test('Частичные события правки и реакции сходятся независимо от порядка', async () => {
  for (const order of ['reaction-first','edit-first']) {
    const {get,group} = await setup();
    get().setCurrentChat(group);
    get().mergeHistory(get().chatVersion,[{id:7,content:'old',change_version:10,reactions:[],group_mention:'here',group_mentioned:true}],null,10);
    if (order === 'reaction-first') {
      get().updateMessageReactions(7,[{emoji:'👍'}],12);
      get().editMessage(7,'new',11,[{user_id:1}],null);
    } else {
      get().editMessage(7,'new',12,[{user_id:1}],null);
      get().updateMessageReactions(7,[{emoji:'👍'}],11);
    }
    const m=get().messages[0];
    assert.equal(m.content,'new');
    assert.equal(m.reactions[0].emoji,'👍');
    assert.equal(m.change_version,12);
    assert.equal(m.group_mentioned,false);
    assert.equal(m.mentions[0].user_id,1);
    get().editMessage(7,'stale',9,[],null);
    get().updateMessageReactions(7,[],9);
    assert.equal(get().messages[0].content,'new');
    assert.equal(get().messages[0].reactions.length,1);
  }
});

test('Полный снимок заполняет пропущенное поле, но не откатывает более новую реакцию', async () => {
  const {get,group}=await setup();
  get().setCurrentChat(group);
  get().mergeHistory(get().chatVersion,[{id:7,content:'old',change_version:10,reactions:[],group_mention:'here',group_mentioned:true}],null,10);
  get().updateMessageReactions(7,[{emoji:'👍'}],12);
  get().applyChanges(get().chatVersion,10,{messages:[{id:7,content:'correct',change_version:11,reactions:[],group_mention:'here'}],deleted_ids:[],sync_cursor:11});
  let m=get().messages[0];
  assert.equal(m.content,'correct');
  assert.equal(m.reactions[0].emoji,'👍');
  assert.equal(m.group_mentioned,true);
  get().applyChanges(get().chatVersion,11,{messages:[{id:7,content:'plain',change_version:13,reactions:[],group_mention:null}],deleted_ids:[],sync_cursor:13});
  m=get().messages[0];
  assert.equal(m.content,'plain');
  assert.equal(m.reactions.length,0);
  assert.notEqual(m.group_mentioned,true);
});

test('Редактор посылает исходный текст для атомарной проверки', async () => {
  const {load,calls}=await setup(()=>Response.json({ok:true}));
  const {editMessageContent}=await load('services/messages.js');
  await editMessageContent(22,7,'new','old');
  assert.deepEqual(JSON.parse(calls.at(-1).opts.body),{new_content:'new',expected_content:'old'});
});
