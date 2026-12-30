import {test} from 'node:test';
import assert from 'node:assert/strict';
import {setup, tick} from './support.mjs';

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
  await createChannel({name:'News',slug:'news',visibility:'public',description:'',posting_policy:'news'});
  assert.equal(JSON.parse(env.calls[5].opts.body).posting_policy,'news');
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


test('Sidebar hide leaves an unrelated or newly selected conversation open', async () => {
  let reply;
  const env = await setup(url => {
    if (url === '/chats/11/visibility') return new Response(null,{status:204});
    if (url === '/chats/') return new Promise(resolve=>{reply=resolve;});
    throw new Error(url);
  });
  const {closeDirectConversation} = await env.load('services/chats.js');
  env.get().setCurrentChat(env.direct);
  env.get().saveDraft(11,'preserve draft',env.get().sessionVersion);
  const closing = closeDirectConversation(11);
  await tick();
  env.get().setCurrentChat(env.group);
  reply(Response.json({chats:[{id:11,hidden:true}]}));
  assert.equal(await closing,true);
  assert.equal(env.get().currentChat.id,22);
  assert.equal(env.get().chats.find(c=>c.id===11).hidden,true);
  assert.equal(env.get().drafts[11],'preserve draft');
});

test('Sidebar marks another conversation unread without closing the current one', async () => {
  const env = await setup((url, opts) => {
    assert.equal(url,'/chats/11/unread');
    assert.equal(opts.method,'PATCH');
    return Response.json({manual_unread_token:'manual-one'});
  });
  const {markUnreadAndClose} = await env.load('services/chats.js');
  env.get().setCurrentChat(env.group);
  assert.equal(await markUnreadAndClose(11),true);
  assert.equal(env.get().currentChat.id,22);
  assert.equal(env.get().chats.find(c=>c.id===11).manual_unread_token,'manual-one');
});
