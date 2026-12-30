import { test } from 'node:test';
import assert from 'node:assert/strict';
import { createGiphySearch } from '../../frontend/src/utils/giphySearch.js';

// Synthetic app identifier only. All requests caught by injected fixture.
const KEY='fixture-key-only-not-real';
const item=(id,change={})=>({
  id,type:'gif',rating:'g',title:'Fixture '+id,url:'https://giphy.com/gifs/'+id,
  username:'fixture-creator',images:{fixed_height_small:{webp:'https://media1.giphy.com/media/'+id+'/100.webp?cid=preserve'}},
  ...change,
});
function page(items,offset=0,total=items.length){
  return new Response(JSON.stringify({data:items,pagination:{count:items.length,offset,total_count:total},meta:{status:200}}),{status:200});
}
function fixture(){
  const calls=[];
  const session=createGiphySearch({apiKey:KEY,fetchImpl:async(url,options)=>{
    calls.push({url,options});
    return calls.length===1?page([item('a'),item('b'),item('a')],0,4):page([item('c')],3,4);
  }});
  return {calls,session};
}

test('direct fixture only after explicit consent, exact query and no Messenger credentials',async()=>{
  const {calls,session}=fixture();
  assert.equal(await session.submit('test'),false);
  assert.equal(calls.length,0);
  session.acceptDisclosure();
  assert.equal(calls.length,0);
  assert.equal(await session.submit('z'.repeat(51)),false);
  assert.equal(calls.length,0);
  const query='  test & + русский  ';
  assert.equal(await session.submit(query),true);
  const {url,options}=calls[0],parsed=new URL(url);
  assert.equal(parsed.origin,'https://api.giphy.com');
  assert.equal(parsed.pathname,'/v1/gifs/search');
  assert.deepEqual(Object.fromEntries(parsed.searchParams),{api_key:KEY,q:query,limit:'12',offset:'0',rating:'g'});
  assert.equal(options.credentials,'omit');
  assert.equal(options.referrerPolicy,'no-referrer');
  assert.equal(options.cache,'no-store');
  assert.equal(options.redirect,'error');
  assert.equal(options.mode,'cors');
  assert.equal(options.headers,undefined);
  assert.equal(session.snapshot().attribution,'Powered By GIPHY');
  assert.deepEqual(session.snapshot().items.map(i=>i.id),['a','b','a']);
  assert.equal(session.snapshot().items[0].credit,'fixture-creator');
  assert.equal(session.snapshot().items[0].previewUrl,'https://media1.giphy.com/media/a/100.webp?cid=preserve');
  assert.equal(await session.more(),true);
  assert.equal(new URL(calls[1].url).searchParams.get('offset'),'3');
  assert.deepEqual(session.snapshot().items.map(i=>i.id),['a','b','a','c']);
  assert.equal(session.snapshot().hasMore,false);
  session.close();
  assert.deepEqual(session.snapshot().items,[]);
});

test('reject entire invalid page; do not silently filter/reorder GIPHY results',async()=>{
  for(const bad of [
    item('unsafe',{rating:'r'}),
    item('sticker',{type:'sticker'}),
    item('bad',{url:'https://evil.example.invalid/'}),
    item('bad',{images:{fixed_height_small:{webp:'https://media1.giphy.com.evil.example.invalid/image.webp'}}}),
  ]){
    const session=createGiphySearch({apiKey:KEY,fetchImpl:async()=>page([item('ok'),bad])});
    session.acceptDisclosure();
    assert.equal(await session.submit('fixture'),false);
    assert.equal(session.snapshot().status,'error');
    assert.deepEqual(session.snapshot().items,[]);
  }
});

test('unavailable provider and oversized payload yield generic errors only',async()=>{
  for(const response of [
    new Response('unavailable '+KEY,{status:401}),
    new Response('x'.repeat(1024*1024+1),{status:200}),
    new Response(JSON.stringify({data:[item('a')],pagination:{count:7,offset:0,total_count:1},meta:{status:200}}),{status:200}),
  ]){
    const session=createGiphySearch({apiKey:KEY,fetchImpl:async()=>response});
    session.acceptDisclosure();
    assert.equal(await session.submit('private query'),false);
    assert.equal(session.snapshot().status,'error');
    assert.equal(JSON.stringify(session.snapshot()).includes(KEY),false);
  }
  assert.throws(()=>createGiphySearch({apiKey:'short',fetchImpl:()=>{}}));
  assert.throws(()=>createGiphySearch({apiKey:KEY})); // no ambient real fetch
});
