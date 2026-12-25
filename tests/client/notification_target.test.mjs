import {test} from 'node:test';
import assert from 'node:assert/strict';
import vm from 'node:vm';
import {readFile} from 'node:fs/promises';
import {MessageChannel} from 'node:worker_threads';
import {notificationHash, notificationOptions, openNotificationTarget, serviceWorkerNotificationTarget} from '../../frontend/src/utils/notificationTarget.js';

const origin = 'https://messenger.test';
const target = {chatId:12,messageId:809};

test('notification target accepts only valid integer identifiers, not URLs or credentials',()=>{
  assert.equal(notificationHash(target),'#message/12/809');
  for (const invalid of [null,{chatId:'12',messageId:809},{chatId:0,messageId:809},{chatId:12,messageId:2147483648},{chatId:-12,messageId:809},{url:'https://evil.test'}]) {
    assert.equal(notificationHash(invalid),null);
  }
  assert.deepEqual(notificationOptions('preview',{...target,url:'https://evil.test',token:'secret'}),{body:'preview',silent:true,tag:'messenger-chat-12',data:target});
  assert.deepEqual(notificationOptions('preview',null),{body:'preview',silent:true,tag:'messenger-msg'});
  const location={hash:'#untouched'};
  assert.equal(openNotificationTarget({chatId:0},location),false);
  assert.equal(location.hash,'#untouched');
  assert.equal(openNotificationTarget(target,location),true);
  assert.equal(location.hash,'#message/12/809');
  const event={data:{type:'messenger_notification_open',target},source:{scriptURL:origin+'/sw.js'}};
  assert.deepEqual(serviceWorkerNotificationTarget(event,origin),target);
  assert.equal(serviceWorkerNotificationTarget({...event,source:{scriptURL:'https://evil.test/sw.js'}},origin),null);
  assert.equal(serviceWorkerNotificationTarget({...event,source:{scriptURL:origin+'/other.js'}},origin),null);
  assert.equal(serviceWorkerNotificationTarget({...event,data:{type:'messenger_notification_open',target:{url:'https://evil.test'}}},origin),null);
});

async function worker(clients) {
  const events={},opened=[],closed=[];
  const self={location:{origin},addEventListener:(name,fn)=>events[name]=fn,clients:{
    matchAll:async()=>clients,openWindow:async url=>opened.push(url),
  }};
  vm.runInNewContext(await readFile(new URL('../../frontend/public/sw.js',import.meta.url),'utf8'),{self,URL,MessageChannel,setTimeout,clearTimeout});
  return {opened,closed,click:async data=>{
    let task;
    events.notificationclick({notification:{data,close:()=>closed.push(true)},waitUntil:promise=>task=promise});
    await task;
  }};
}
function client(url,{ack=true,focused=false,visibilityState='hidden'}={}) {
  const messages=[],focus=[];
  return {url,focused,visibilityState,messages,focusCalls:focus,
    postMessage(data,ports) { messages.push(data); if (ack) { ports[0].postMessage({accepted:true}); ports[0].close(); } },
    async focus() { focus.push(true); },
  };
}

test('service worker prefers a focused app, posts exact IDs and never reloads it',async()=>{
  const hidden=client(origin+'/');
  const focused=client(origin+'/?update=1',{focused:true,visibilityState:'visible'});
  const foreign=client('https://evil.test/',{focused:true});
  const docs=client(origin+'/docs',{focused:true});
  const sw=await worker([hidden,foreign,docs,focused]);
  await sw.click({...target,url:'https://evil.test'});
  assert.equal(sw.closed.length,1);
  assert.equal(sw.opened.length,0);
  assert.equal(focused.focusCalls.length,1);
  assert.equal(hidden.focusCalls.length+foreign.focusCalls.length+docs.focusCalls.length,0);
  assert.equal(JSON.stringify(focused.messages),JSON.stringify([{type:'messenger_notification_open',target}]));
});

test('stale tab without acknowledgement does not swallow click or reload',async()=>{
  const stale=client(origin+'/',{ack:false,focused:true});
  const sw=await worker([stale]);
  await sw.click(target);
  assert.equal(stale.focusCalls.length,0);
  assert.deepEqual(sw.opened,[origin+'/#message/12/809']);
});

test('no app tab opens same-origin message link, invalid data only opens app root',async()=>{
  const sw=await worker([client('https://evil.test/')]);
  await sw.click(target);
  await sw.click({chatId:'12',messageId:809,url:'https://evil.test'});
  assert.deepEqual(sw.opened,[origin+'/#message/12/809',origin+'/']);
});
