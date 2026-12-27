import { test } from 'node:test';
import assert from 'node:assert/strict';
import { setup, mockToken, tick } from './support.mjs';

const codes=Array.from({length:10},(_,i)=>'msng_2fa_'+String(i).repeat(32));
const challenge={mfa_required:true,login_ticket:'secret-ticket',expires_in:300};
const recovery={recovery_required:true,purpose:'recovery',setup_ticket:'secret-proof',seed:'secret-seed',backup_codes:codes,expires_in:600};
const bearer=access_token=>({access_token,token_type:'bearer'});
const result=(status,data)=>({status,data});

test('strict HTTP status and discriminants; only 200 valid bearer can authorize',async()=>{
  const env=await setup();
  const {loginResult,factorReady,stepUpBody}=await env.load('services/totp.js');
  const valid=bearer(mockToken('7','s'));
  assert.equal(loginResult(result(202,challenge)),'challenge');
  assert.equal(loginResult(result(202,recovery)),'recovery');
  for(const payload of [null,result(202,valid),result(200,challenge),result(202,{...challenge,...valid}),
    result(202,{...recovery,...valid}),result(200,{access_token:'not-jwt',token_type:'bearer'}),
    result(200,{...valid,mfa_required:false}),result(200,{...valid,setup_ticket:'mixed'})])
    assert.equal(loginResult(payload),'invalid');
  assert.equal(loginResult(result(200,valid)),'session');
  assert.equal(factorReady('totp','000001'),true);
  assert.equal(factorReady('totp','１２３４５６'),false);
  assert.equal(factorReady('backup','msng_saved_'+ 'a'.repeat(32)),false);
  assert.equal(factorReady('backup',codes[0]),true);
  assert.equal(JSON.stringify(stepUpBody(false,'totp','123456')),'{}');
  assert.equal(JSON.stringify(stepUpBody(true,'totp','123456')),'{"mfa_method":"totp","mfa_code":"123456"}');
});

test('public credential exchanges omit Authorization and all credential exchanges never refresh',async()=>{
  const env=await setup(()=>Response.json({detail:'Unverified'},{status:401}));
  env.get().setToken(mockToken('1','a'));
  const {totpExchange}=await env.load('services/totp.js');
  const {login,register}=await env.load('services/auth.js');
  await assert.rejects(login('test','password'));
  await assert.rejects(register('test','password','invite'));
  for(const path of ['/auth/login/totp','/auth/login/totp/cancel','/auth/totp/recovery/confirm','/auth/totp/recovery/cancel','/auth/totp/confirm','/auth/totp/disable','/auth/totp/cancel']){
    await assert.rejects(totpExchange(path,{code:'000001'}));
  }
  assert.equal(env.calls.length,9);
  assert.ok(env.calls.every(call=>!call.url.includes('refresh')));
  for(const call of env.calls.slice(0,6))assert.equal(new Headers(call.opts.headers).get('authorization'),null);
  for(const call of env.calls.slice(6))assert.ok(new Headers(call.opts.headers).get('authorization'));
  assert.ok(!JSON.stringify([...env.storage]).includes('000001'));
});

test('202 password and final-backup exchanges do not mutate local session or persisted secrets',async()=>{
  const env=await setup(url=>Response.json(url==='/auth/login'?challenge:recovery,{status:202}));
  env.get().logout();
  const {login}=await env.load('services/auth.js');
  const {totpExchange,loginResult,captureLoginAttempt,acceptLogin}=await env.load('services/totp.js');
  const attempt=captureLoginAttempt();
  const initial=await login('synthetic','password');
  assert.equal(loginResult(initial),'challenge');
  assert.equal(acceptLogin(attempt,initial),false);
  const last=await totpExchange('/auth/login/totp',{login_ticket:challenge.login_ticket,method:'backup',code:codes[0]});
  assert.equal(loginResult(last),'recovery');
  assert.equal(acceptLogin(attempt,last),false);
  assert.equal(env.get().token,null);
  assert.ok(!JSON.stringify([...env.storage]).includes('secret-'));
  assert.ok(env.calls.every(call=>!call.wireUrl.includes('secret-')));
});

for(const mode of ['password','factor'])test('late '+mode+' response cannot replace newer tab; exact late SID revoked only',async()=>{
  const deferred=Promise.withResolvers();
  const env=await setup(url=>url==='/auth/logout'?new Response(null,{status:204}):deferred.promise);
  env.get().logout();
  const {login}=await env.load('services/auth.js');
  const {totpExchange,captureLoginAttempt,acceptLogin,cancelLoginResult}=await env.load('services/totp.js');
  const attempt=captureLoginAttempt();
  const pending=mode==='password'?login('synthetic','password'):totpExchange('/auth/login/totp',{login_ticket:'ticket',method:'totp',code:'000001'});
  await tick();
  const current=mockToken('9','new');
  env.storage.set('msng_token',current);
  env.storage.set('msng_draft_owner_v1','9:new');
  env.storage.set('msng_draft_v1:9:new:chat:11','new draft');
  const late=mockToken('7','old');
  deferred.resolve(Response.json(bearer(late)));
  const response=await pending;
  assert.equal(acceptLogin(attempt,response),false);
  await cancelLoginResult(response);
  assert.equal(env.storage.get('msng_token'),current);
  assert.equal(env.storage.get('msng_draft_v1:9:new:chat:11'),'new draft');
  assert.equal(env.get().token,null);
  const revoke=env.calls.at(-1);
  assert.equal(revoke.url,'/auth/logout');
  assert.equal(revoke.opts.credentials,'omit');
  assert.equal(new Headers(revoke.opts.headers).get('authorization'),'Bearer '+late);
});

test('cross-tab null-to-login-to-logout ABA invalidates password attempt and preserves new proof',async()=>{
  const env=await setup(()=>new Response(null,{status:204}));
  env.get().logout();
  const {captureLoginAttempt,acceptLogin,cancelLoginResult}=await env.load('services/totp.js');
  const attempt=captureLoginAttempt();
  env.storage.set('msng_token',mockToken('7','new'));
  env.get().invalidateAuthAttempt();
  env.storage.delete('msng_token');
  env.get().invalidateAuthAttempt();
  assert.equal(acceptLogin(attempt,result(200,bearer(mockToken('7','old')))),false);
  await cancelLoginResult(result(202,recovery));
  assert.equal(env.calls.at(-1).url,'/auth/totp/recovery/cancel');
  assert.deepEqual(JSON.parse(env.calls.at(-1).opts.body),{setup_ticket:recovery.setup_ticket});
  assert.equal(env.get().token,null);
});

test('credential commit guard rejects stale attempt before request, even without Web Locks',async()=>{
  const env=await setup();
  env.get().logout();
  const {captureLoginAttempt,withCredentialCommit}=await env.load('services/totp.js');
  const attempt=captureLoginAttempt();
  env.get().invalidateAuthAttempt();
  let called=false;
  await assert.rejects(withCredentialCommit(attempt,()=>{called=true;}));
  assert.equal(called,false);
});

test('Web Locks guard does not queue or execute credential commit in busy tab',async()=>{
  let requested;
  const env=await setup(undefined,{navigatorApi:{locks:{request:(name,opts,fn)=>{
    requested={name,opts};return fn(null);
  }}}});
  env.get().logout();
  const {captureLoginAttempt,withCredentialCommit}=await env.load('services/totp.js');
  const attempt=captureLoginAttempt();
  let called=false;
  await assert.rejects(withCredentialCommit(attempt,()=>{called=true;}));
  assert.equal(called,false);
  assert.equal(requested.name,'messenger:credential-commit');
  assert.equal(requested.opts.ifAvailable,true);
});

test('explicit login in signed-out tab can replace a stable existing stored session',async()=>{
  const env=await setup();
  env.get().logout();
  const prior=mockToken('9','other-tab');
  const next=mockToken('7','explicit-switch');
  env.storage.set('msng_token',prior);
  const {captureLoginAttempt,loginAttemptCurrent,acceptLogin}=await env.load('services/totp.js');
  const attempt=captureLoginAttempt();
  assert.equal(attempt.savedToken,prior);
  assert.equal(loginAttemptCurrent(attempt),true);
  assert.equal(acceptLogin(attempt,result(200,bearer(next))),true);
  assert.equal(env.get().token,next);
  assert.equal(env.storage.get('msng_token'),next);
});

test('stable nonnull baseline must still fail closed after token change or storage ABA',async()=>{
  const env=await setup();
  env.get().logout();
  const prior=mockToken('9','other-tab');
  env.storage.set('msng_token',prior);
  const {captureLoginAttempt,loginAttemptCurrent,acceptLogin}=await env.load('services/totp.js');
  const attempt=captureLoginAttempt();
  const replacement=mockToken('10','newer');
  env.storage.set('msng_token',replacement);
  assert.equal(loginAttemptCurrent(attempt),false);
  assert.equal(acceptLogin(attempt,result(200,bearer(mockToken('7','stale')))),false);
  assert.equal(env.storage.get('msng_token'),replacement);
  env.storage.set('msng_token',prior);
  env.get().invalidateAuthAttempt();
  assert.equal(loginAttemptCurrent(attempt),false);
  assert.equal(env.storage.get('msng_token'),prior);
});
