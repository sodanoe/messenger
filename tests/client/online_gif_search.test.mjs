import { test } from 'node:test';
import assert from 'node:assert/strict';
import { createOnlineGifSearch, GIF_SEARCH_PAGE_SIZE } from '../../frontend/src/utils/onlineGifSearch.js';

// Fixture only: no HTTP calls, real assets or provider SDK. The application
// never imports this adapter. Reserved .invalid hosts guarantee no live origin.
const policy={
  attribution:'Fixture only',
  previewOrigins:['https://preview.example.invalid'],
  sourceOrigins:['https://source.example.invalid'],
};
function result(id='one',overrides={}) {
  return {id,title:'Example GIF',safe:true,
    previewUrl:'https://preview.example.invalid/'+id+'.gif?rendition=small',
    sourceUrl:'https://source.example.invalid/'+id, ...overrides};
}
function deferred() {
  let resolve,reject;
  const promise=new Promise((ok,fail)=>{resolve=ok;reject=fail;});
  return {promise,resolve,reject};
}
function fixture() {
  const calls=[];
  const adapter={search(request) {
    const response=deferred();
    calls.push({request,...response});
    return response.promise;
  }};
  const session=createOnlineGifSearch({adapter,policy});
  return {session,calls};
}

test('disabled by default; explicit consent and explicit bounded query are prerequisites',async()=>{
  const disabled=createOnlineGifSearch();
  assert.equal(disabled.snapshot().status,'disabled');
  assert.equal(disabled.acceptDisclosure(),false);
  assert.equal(await disabled.submit('hello'),false);
  const {session,calls}=fixture();
  assert.equal(session.snapshot().status,'consent-required');
  assert.equal(await session.submit('hello'),false);
  assert.equal(calls.length,0);
  assert.equal(session.acceptDisclosure(),true);
  assert.equal(calls.length,0);
  for(const query of [null,'',' '.repeat(5),'a'.repeat(101),'bad\u0000query','bad\u0085query']) {
    assert.equal(await session.submit(query),false);
  }
  assert.equal(calls.length,0);
  const pending=session.submit('  cat  ');
  assert.equal(calls.length,1);
  const sent=calls[0].request;
  assert.deepEqual(Object.keys(sent).sort(),['cursor','limit','query','signal']);
  assert.equal(sent.query,'cat');
  assert.equal(sent.limit,GIF_SEARCH_PAGE_SIZE);
  assert.equal(sent.cursor,null);
  assert.equal(session.snapshot().status,'searching');
  // Search terms are ephemeral, not published in the state.
  assert.equal(JSON.stringify(session.snapshot()).includes('cat'),false);
  calls[0].resolve({items:[result()],nextCursor:null});
  assert.equal(await pending,true);
  assert.equal(session.snapshot().status,'ready');
  assert.equal(session.snapshot().items.length,1);
});

test('filter moderation and origins, retain plain text and original authorized URL only',async()=>{
  const {session,calls}=fixture();session.acceptDisclosure();
  const pending=session.submit('fixture');
  const valid=result('valid',{unnecessary:'PRIVATE',bytes:new Uint8Array(2)});
  calls[0].resolve({items:[
    valid,
    result('unsafe',{safe:false}),
    result('unknown',{safe:undefined}),
    result('evil',{previewUrl:'https://preview.example.invalid.evil.example.invalid/a.gif'}),
    result('scheme',{previewUrl:'http://preview.example.invalid/a.gif'}),
    result('credential',{previewUrl:'https://foo:bar@preview.example.invalid/a.gif'}),
    result('javascript',{sourceUrl:'javascript:alert(1)'}),
    result('relative',{sourceUrl:'/local'}),
    result('cross',{sourceUrl:'https://preview.example.invalid/a.gif'}),
    result('title',{title:'bad\u0000title'}),
    result('c1',{title:'bad\u0085title'}),
    result('html',{title:'<b>untrusted text</b>'}),
  ],nextCursor:'opaque'});
  assert.equal(await pending,true);
  const state=session.snapshot();
  assert.deepEqual(state.items.map(x=>x.id),['valid','html']);
  assert.deepEqual(Object.keys(state.items[0]),['id','title','previewUrl','sourceUrl']);
  assert.equal(state.items[0].previewUrl,valid.previewUrl);
  assert.equal(state.items[1].title,'<b>untrusted text</b>'); // render as text only
  assert.ok(Object.isFrozen(state.items));
  assert.ok(Object.isFrozen(state.items[0]));
  assert.equal(state.attribution,'Fixture only');
  assert.equal(state.hasMore,true);
});

test('request epochs abort and discard stale replies, revoke and close erase results',async()=>{
  const {session,calls}=fixture();session.acceptDisclosure();
  const stale=session.submit('first');
  const latest=session.submit('second');
  assert.equal(calls[0].request.signal.aborted,true);
  calls[1].resolve({items:[result('new')],nextCursor:'next'});
  assert.equal(await latest,true);
  calls[0].resolve({items:[result('old')],nextCursor:null}); // adapter ignores AbortSignal
  assert.equal(await stale,false);
  assert.deepEqual(session.snapshot().items.map(x=>x.id),['new']);
  const more=session.more();
  session.revoke();
  assert.equal(calls[2].request.signal.aborted,true);
  calls[2].resolve({items:[result('late')],nextCursor:'next2'});
  assert.equal(await more,false);
  assert.deepEqual(session.snapshot().items,[]);
  assert.equal(session.snapshot().status,'consent-required');
  assert.equal(await session.more(),false);
  assert.equal(session.acceptDisclosure(),true);
  const closing=session.submit('last');
  session.close();
  assert.equal(calls[3].request.signal.aborted,true);
  calls[3].reject(new Error('PRIVATE QUERY and token'));
  assert.equal(await closing,false);
  assert.equal(session.snapshot().status,'disabled');
  assert.equal(session.acceptDisclosure(),false);
});

test('pagination bounded, deduplicated and never automatic; repeat cursor terminates',async()=>{
  const {session,calls}=fixture();session.acceptDisclosure();
  let pending=session.submit('hello');
  calls[0].resolve({items:[result('one'),result('one')],nextCursor:'p2'});
  await pending;
  assert.equal(calls.length,1);
  assert.equal(session.snapshot().items.length,1);
  pending=session.more();
  assert.equal(calls[1].request.cursor,'p2');
  assert.equal(calls[1].request.query,'hello');
  assert.equal(await session.more(),false);
  calls[1].resolve({items:[result('one'),result('two')],nextCursor:'p2'});
  await pending;
  assert.deepEqual(session.snapshot().items.map(x=>x.id),['one','two']);
  assert.equal(session.snapshot().hasMore,false);
  assert.equal(await session.more(),false);
});

test('more caps total in-memory previews at 48 and rejects malformed/oversize pages',async()=>{
  const {session,calls}=fixture();session.acceptDisclosure();
  let pending=session.submit('hello');
  for(let page=0;page<4;page++) {
    calls[page].resolve({items:Array.from({length:12},(_,i)=>result('p'+page+'-'+i)),nextCursor:'p'+(page+1)});
    assert.equal(await pending,true);
    if(page<3)pending=session.more();
  }
  assert.equal(session.snapshot().items.length,48);
  assert.equal(session.snapshot().hasMore,false);
  assert.equal(calls.length,4);

  pending=session.submit('again');
  calls[4].resolve({items:Array.from({length:13},(_,i)=>result('too'+i)),nextCursor:null});
  assert.equal(await pending,false);
  assert.equal(session.snapshot().status,'error');
  pending=session.submit('opaque');
  calls[5].resolve({items:[result()],nextCursor:'x'.repeat(257)});
  assert.equal(await pending,false);
  assert.equal(session.snapshot().status,'error');
});

test('provider errors and invalid configuration fail without leaking text',async()=>{
  const {session,calls}=fixture();session.acceptDisclosure();
  const pending=session.submit('query');
  calls[0].reject(new Error('private query/secret=not-for-ui'));
  assert.equal(await pending,false);
  assert.deepEqual(session.snapshot(),{status:'error',items:[],hasMore:false,attribution:'Fixture only'});
  assert.throws(()=>createOnlineGifSearch({adapter:{search(){}},policy:{...policy,previewOrigins:['https://preview.example.invalid/path']}}));
  assert.throws(()=>createOnlineGifSearch({adapter:{search(){}},policy:{...policy,sourceOrigins:['http://source.example.invalid']}}));
});

test('fixture search has no implicit browser networking or persistence',async()=>{
  const keys=['fetch','localStorage','sessionStorage','indexedDB'];
  const original=keys.map(k=>[k,Object.getOwnPropertyDescriptor(globalThis,k)]);
  try {
    for(const key of keys)Object.defineProperty(globalThis,key,{
      configurable:true,
      get(){throw new Error('unexpected global access: '+key);},
    });
    const {session,calls}=fixture();
    session.acceptDisclosure();
    const pending=session.submit('transient only');
    calls[0].resolve({items:[result()],nextCursor:null});
    assert.equal(await pending,true);
    session.close();
    assert.equal(session.snapshot().items.length,0);
  } finally {
    for(const [key,descriptor] of original) {
      if(descriptor)Object.defineProperty(globalThis,key,descriptor); else delete globalThis[key];
    }
  }
});

test('observer revocation or reentrant search prevents obsolete transport invocation',async()=>{
  let session;
  let calls=0;
  session=createOnlineGifSearch({policy,adapter:{async search(){calls++;return {items:[]};}},onChange:s=>{
    if(s.status==='searching')session.revoke();
  }});
  session.acceptDisclosure();
  assert.equal(await session.submit('never send'),false);
  assert.equal(calls,0);
  assert.equal(session.snapshot().status,'consent-required');

  const queries=[];
  let next,started=false;
  session=createOnlineGifSearch({policy,adapter:{async search(req){queries.push(req.query);return {items:[result()]};}},onChange:s=>{
    if(s.status==='searching'&&!started){started=true;next=session.submit('second');}
  }});
  session.acceptDisclosure();
  assert.equal(await session.submit('first'),false);
  assert.equal(await next,true);
  assert.deepEqual(queries,['second']);
  assert.equal(session.snapshot().status,'ready');
});

test('observer errors and incomplete provider wiring cannot corrupt search state',async()=>{
  assert.throws(()=>createOnlineGifSearch({policy}));
  assert.throws(()=>createOnlineGifSearch({adapter:{search(){}}}));
  const session=createOnlineGifSearch({
    policy,adapter:{async search(){return {items:[result()]};}},
    onChange(){throw new Error('UI observer failure');}
  });
  assert.equal(session.acceptDisclosure(),true);
  assert.equal(session.acceptDisclosure(),false);
  assert.equal(await session.submit('fixture'),true);
  assert.equal(session.snapshot().status,'ready');
  session.close();
  assert.equal(session.snapshot().status,'disabled');
});

test('reject ambiguous URL text and Unicode format controls',async()=>{
  const {session,calls}=fixture();session.acceptDisclosure();
  const pending=session.submit('fixture');
  calls[0].resolve({items:[
    result('space',{previewUrl:' https://preview.example.invalid/space.gif'}),
    result('slash',{previewUrl:'https:\\preview.example.invalid\\slash.gif'}),
    result('missing-slash',{previewUrl:'https:preview.example.invalid/slash.gif'}),
    result('trailing-dot',{previewUrl:'https://preview.example.invalid./dot.gif'}),
    result('bidi',{title:'\u202egif'}),
    result('zero-width',{title:'\u200bx'}),
    result('valid',{previewUrl:'https://preview.example.invalid:443/valid.gif?tracked=1#fragment'}),
  ]});
  assert.equal(await pending,true);
  assert.deepEqual(session.snapshot().items.map(i=>i.id),['valid']);
  const next=session.submit('cursor');
  calls[1].resolve({items:[result()],nextCursor:'   '});
  assert.equal(await next,false);
  assert.equal(session.snapshot().status,'error');
  assert.equal(await session.submit('bad\u202equery'),false);
  assert.equal(calls.length,2);
});
