import {test} from 'node:test';
import assert from 'node:assert/strict';
import {setup} from './support.mjs';

test('pin endpoints are scoped to one conversation; preference state is shared', async () => {
  const env = await setup((url, opts) => Response.json(url.includes('/pins?') ? {messages:[],next_cursor:null,can_modify:true} : {pinned:opts.method==='PATCH',can_modify:true}));
  const {listPinnedMessages,getMessagePinned,setMessagePinned}=await env.load('services/pinnedMessages.js');
  const before=env.get().pinRevision;
  assert.equal((await getMessagePinned(22,99)).pinned,false);
  await listPinnedMessages(22,12);
  await setMessagePinned(22,99,true);
  assert.deepEqual(env.calls.map(c=>[c.url,c.opts.method]),[
    ['/chats/22/messages/99/pinned','GET'],
    ['/chats/22/pins?limit=50&cursor=12','GET'],
    ['/chats/22/messages/99/pinned','PATCH'],
  ]);
  assert.deepEqual(JSON.parse(env.calls[2].opts.body),{pinned:true});
  assert.equal(env.get().pinRevision,before+1);
});

test('pin events refresh only the open conversation', async t=>{
  const env=await setup();
  env.get().setCurrentChat(env.group);
  const ws=await env.connect(t);
  const before=env.get().pinRevision;
  ws.receive({type:'pins_updated',chat_id:11});
  assert.equal(env.get().pinRevision,before);
  ws.receive({type:'pins_updated',chat_id:22});
  assert.equal(env.get().pinRevision,before+1);
});
