import {test} from 'node:test';
import assert from 'node:assert/strict';
import {setup} from './support.mjs';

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
  await mentionSuggestions(22,'he',undefined,true);
  assert.equal(env.calls[1].url,'/chats/22/mentionable?q=he&limit=20&include_groups=true');
  for (const text of ['https://site.test/?q=@he','www.example.com/@ch','`@here','```js\n@ch','~~~\n@he','\\@here']) {
    assert.equal(findMentionQuery(text,text.length),null);
  }
  assert.equal(findMentionQuery('@{here',6).braced,true);
});

test('Group pings require a private live target and honor notification settings', async t => {
  const env = await setup();
  const ws = await env.connect(t);
  const event = {type:'new_message',chat_id:22,sender_id:2,content:'@here',group_mention:'here'};
  env.get().setMe({id:1,notification_level:'mentions'});
  ws.receive({...event,id:31});
  assert.equal(env.notifications.length,0);
  const targeted = {...event,group_mentioned:true};
  ws.receive({...targeted,id:32});
  ws.receive({...targeted,id:32});
  assert.equal(env.notifications.length,1);
  ws.receive({...targeted,id:33,replay:true});
  ws.receive({...targeted,id:34,sender_id:1});
  env.get().setChats([{...env.group,notifications_muted:true}]);
  ws.receive({...targeted,id:35});
  env.get().setChats([env.group]);
  env.get().setMe({id:1,notification_level:'off'});
  ws.receive({...targeted,id:36});
  env.get().setMe({id:1,notification_level:'all'});
  ws.receive({...event,id:37});
  assert.equal(env.notifications.length,1);
  env.get().setCurrentChat(env.group);
  ws.receive({...targeted,id:38});
  ws.receive({type:'message_edited',chat_id:22,message_id:38,content:'removed',group_mention:null,mentions:[]});
  assert.equal(env.get().messages.find(item=>item.id===38).group_mention,null);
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

test('Thread subscription event refreshes only the current thread and global personal inbox', async t => {
  const env = await setup();
  env.get().setCurrentChat(env.group);
  const ws = await env.connect(t);
  const before = env.get().threadInboxRevision;
  ws.receive({type:'thread_follow_updated',chat_id:env.group.id,root_id:55});
  assert.equal(env.get().threadInboxRevision,before+1);
  assert.ok(env.get().threadRootRevisions.get(55)>0);
  ws.receive({type:'thread_follow_updated',chat_id:env.direct.id,root_id:66});
  assert.equal(env.get().threadInboxRevision,before+2);
  assert.equal(env.get().threadRootRevisions.has(66),false);
});

test('Thread replies never consume or create the timeline unread flag', async t => {
  const env = await setup();
  env.get().setChats([{...env.group, last_message_id:10, last_incoming_id:10,
    last_timeline_incoming_id:10, read_through:10, timeline_has_unread:false}]);
  const ws = await env.connect(t);
  ws.receive({type:'new_message',chat_id:22,id:13,thread_root_id:10,sender_id:2,content:'thread'});
  assert.equal(env.get().chats[0].has_unread,false);
  assert.equal(env.get().chats[0].last_timeline_incoming_id,10);
  ws.receive({type:'new_message',chat_id:22,id:12,sender_id:2,content:'out-of-order timeline'});
  assert.equal(env.get().chats[0].has_unread,true);
  assert.equal(env.get().chats[0].last_timeline_incoming_id,12);
  assert.equal(env.get().chats[0].last_message_id,13);
  env.get().markRead(22,12);
  assert.equal(env.get().chats[0].has_unread,false);
});

test('Thread read requests use the scoped endpoint', async () => {
  const env = await setup(() => Response.json({following:true,read_through:12}));
  const {markThreadRead} = await env.load('services/threads.js');
  assert.equal((await markThreadRead(22,10,12)).read_through,12);
  assert.equal(env.calls[0].url,'/chats/22/threads/10/read');
  assert.deepEqual(JSON.parse(env.calls[0].opts.body),{message_id:12});
});
