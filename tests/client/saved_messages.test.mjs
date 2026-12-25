import {test} from 'node:test';
import assert from 'node:assert/strict';
import {setup} from './support.mjs';

test('saved message endpoints are personal and requests do not create chat read receipts', async () => {
  const env = await setup((url, opts) => Response.json(url.startsWith('/saved/') ? {messages:[],next_cursor:null} : {saved:opts.method==='PATCH'}));
  const {listSavedMessages,getMessageSaved,setMessageSaved} = await env.load('services/savedMessages.js');
  const before = env.get().savedInboxRevision;
  assert.equal((await getMessageSaved(22,99)).saved,false);
  await listSavedMessages(42);
  await setMessageSaved(22,99,true);
  assert.deepEqual(env.calls.map(c=>[c.url,c.opts.method]),[
    ['/chats/22/messages/99/saved','GET'],
    ['/saved/?limit=50&cursor=42','GET'],
    ['/chats/22/messages/99/saved','PATCH'],
  ]);
  assert.deepEqual(JSON.parse(env.calls[2].opts.body),{saved:true});
  assert.equal(env.get().savedInboxRevision,before+1);
});

test('personal saved inbox refreshes from private realtime changes and clears on logout', async t => {
  const env = await setup();
  const ws = await env.connect(t);
  const initial = env.get().savedInboxRevision;
  ws.receive({type:'saved_messages_updated',user_id:1});
  assert.equal(env.get().savedInboxRevision,initial+1);
  env.get().logout();
  assert.equal(env.get().savedInboxRevision,0);
});
