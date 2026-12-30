import test from 'node:test';
import assert from 'node:assert/strict';
import {enrollPush,pushCanEnroll,pushSupported} from '../../frontend/src/utils/pushEnrollment.js';
const status={enrollment_enabled:true,delivery_available:true,application_server_key:'A'.repeat(87)};
function mockEnv(){
  const calls=[];
  const subscription={toJSON:()=>({endpoint:'synthetic',keys:{}}),unsubscribe:async()=>{calls.push('unsubscribe');}};
  const registration={pushManager:{getSubscription:async()=>null,subscribe:async options=>{
    calls.push('subscribe');assert.equal(options.userVisibleOnly,true);assert.equal(options.applicationServerKey.length,65);return subscription;
  }}};
  const Notification=function(){};
  Notification.permission='default';
  Notification.requestPermission=async()=>{calls.push('permission');return 'granted';};
  return {calls,env:{Notification,PushManager:function(){},isSecureContext:true,atob:globalThis.atob,
    navigator:{serviceWorker:{register:async()=>{calls.push('register');},ready:Promise.resolve(registration)}}}};
}
test('push feature disabled by default; no implicit permission, registration or provider access',async()=>{
  const {env,calls}=mockEnv();
  assert.ok(pushSupported(env));
  assert.equal(pushCanEnroll({...status,delivery_available:false},env),false);
  assert.equal(await enrollPush({status:{...status,delivery_available:false},env,isCurrent:()=>true,save:()=>{throw Error('unexpected');}}),null);
  assert.deepEqual(calls,[]);
});
test('explicit future opt-in uses local registration and rolls back only new subscription on failure',async()=>{
  let {env,calls}=mockEnv();
  const result=await enrollPush({status,env,isCurrent:()=>true,save:async value=>{calls.push('save');assert.equal(value.endpoint,'synthetic');return {id:'opaque'};}});
  assert.deepEqual(result,{id:'opaque'});
  assert.deepEqual(calls,['permission','register','subscribe','save']);
  ({env,calls}=mockEnv());
  await assert.rejects(enrollPush({status,env,isCurrent:()=>true,save:async()=>{throw Error('failed');}}));
  assert.deepEqual(calls,['permission','register','subscribe','unsubscribe']);
});
test('service worker only displays generic background alerts and ignores arbitrary fields',async()=>{
  const {readFile}=await import('node:fs/promises');
  const vm=await import('node:vm');
  const handlers={},notices=[];
  const self={addEventListener:(type,fn)=>handlers[type]=fn,registration:{showNotification:async(...args)=>{notices.push(args);}}};
  vm.runInNewContext(await readFile(new URL('../../frontend/public/sw.js',import.meta.url),'utf8'),{self});
  let pending;
  handlers.push({data:{json:()=>({type:'unknown'})},waitUntil:value=>{pending=value;}});
  assert.equal(pending,undefined);
  handlers.push({data:{json:()=>({type:'messenger_push_v1',sender:'private',body:'private',url:'https://example.invalid'})},waitUntil:value=>{pending=value;}});
  await pending;
  assert.equal(notices.length,1);
  assert.equal(notices[0][0],'Messenger');
  assert.equal(notices[0][1].body,'Новое сообщение');
  assert.equal(notices[0][1].data,undefined);
});
test('denied or dismissed browser permission is explicit and cannot stage a subscription',async()=>{
  for(const [permission,expected] of [['denied','permission_denied'],['default','permission_cancelled']]){
    const {env,calls}=mockEnv();
    env.Notification.permission=permission;
    env.Notification.requestPermission=async()=>{calls.push('permission');return 'default';};
    await assert.rejects(enrollPush({status,env,isCurrent:()=>true,save:()=>{throw Error('unexpected save');}}),{code:expected});
    assert.deepEqual(calls,permission==='denied'?[]:['permission']);
  }
});
test('service worker activation timeout is bounded and does not subscribe or persist',async()=>{
  const {env,calls}=mockEnv();
  env.navigator.serviceWorker.ready=new Promise(()=>{});
  await assert.rejects(enrollPush({status,env,isCurrent:()=>true,readyTimeoutMs:5,save:()=>{throw Error('unexpected save');}}),{code:'worker_timeout'});
  assert.deepEqual(calls,['permission','register']);
});
