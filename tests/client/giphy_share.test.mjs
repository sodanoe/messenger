import { test } from 'node:test';
import assert from 'node:assert/strict';
import { parseGiphyPermalink,messageGiphyLinks } from '../../frontend/src/utils/giphyPermalink.js';
import { fetchGiphyPreview } from '../../frontend/src/utils/giphySearch.js';

const URL='https://giphy.com/gifs/funny-cat-AbC123';
const KEY='fixture-key-only-not-real';
const item={id:'AbC123',type:'gif',rating:'g',title:'Fixture',url:URL,username:'artist',
  images:{fixed_width:{webp:'https://media1.giphy.com/media/AbC123/200.webp?cid=preserved'}}};
const response=data=>new Response(JSON.stringify({data,meta:{status:200}}),{status:200});

test('accept exact GIPHY permalink only, extract opaque alphanumeric ID',()=>{
  assert.deepEqual(parseGiphyPermalink(URL),{id:'AbC123',url:URL});
  assert.equal(parseGiphyPermalink('https://www.giphy.com/gifs/AbC123/').id,'AbC123');
  for(const candidate of [URL+'\n',URL+'?x=1',URL+'#x',URL+'/other','http://giphy.com/gifs/AbC123',
    'https://giphy.com.evil.example/gifs/AbC123','https://giphy.com@evil.example/gifs/AbC123',
    'https://media.giphy.com/media/AbC123/giphy.gif','https://gph.is/gif','https://giphy.com:443/gifs/AbC123',
    'https://giphy.com/gifs/%41bC123','https://giphy.com/gifs/AbC123\\foo'])assert.equal(parseGiphyPermalink(candidate),null,candidate);
});

test('visible permalink in ordinary and rich message body only (not code or hidden label)',()=>{
  assert.deepEqual(messageGiphyLinks({content:'Look '+URL+'\n'+URL}),[{id:'AbC123',url:URL}]);
  for(const content of ['`'+URL+'`','```\n'+URL+'\n```','[click me]('+URL+')','![]('+URL+')'])
    assert.deepEqual(messageGiphyLinks({content}),[],content);
  const rich_content={blocks:[{type:'paragraph',runs:[{text:'Look ' ,marks:[]},
    {text:URL,marks:[{type:'link',href:URL}]}]}]};
  assert.deepEqual(messageGiphyLinks({content:'Look '+URL,content_format:'rich-v1',rich_content}),[{id:'AbC123',url:URL}]);
  assert.deepEqual(messageGiphyLinks({content:URL,content_format:'rich-v1',rich_content:{blocks:[{type:'code_block',text:URL}]}}),[]);
  assert.deepEqual(messageGiphyLinks({content:URL,content_format:'unknown'}),[]);
});

test('recipient Get-by-ID returns exact rated preview through mocked direct request',async()=>{
  const controller=new AbortController();
  const calls=[];
  const result=await fetchGiphyPreview({apiKey:KEY,permalink:URL,signal:controller.signal,fetchImpl:async(url,options)=>{
    calls.push({url,options});return response(item);
  }});
  assert.deepEqual(result,{previewUrl:item.images.fixed_width.webp,title:'Fixture',credit:'artist'});
  assert.equal(calls.length,1);
  const request=new globalThis.URL(calls[0].url);
  assert.equal(request.origin,'https://api.giphy.com');
  assert.equal(request.pathname,'/v1/gifs/AbC123');
  assert.deepEqual(Object.fromEntries(request.searchParams),{api_key:KEY,rating:'g'});
  assert.equal(calls[0].options.cache,'no-store');
  assert.equal(calls[0].options.credentials,'omit');
  assert.equal(calls[0].options.referrerPolicy,'no-referrer');
  assert.equal(calls[0].options.redirect,'error');
  assert.equal(calls[0].options.headers,undefined);
});

test('reject mismatched ID, blocked rating, unknown origin and unavailable GIPHY',async()=>{
  for(const candidate of [[],{...item,id:'another'},{...item,rating:'r'},{...item,type:'sticker'},
    {...item,url:'https://giphy.com/gifs/wrong'}, {...item,images:{fixed_width:{webp:'https://media1.giphy.com.evil.example/a.gif'}}}]) {
    await assert.rejects(fetchGiphyPreview({apiKey:KEY,permalink:URL,signal:new AbortController().signal,fetchImpl:async()=>response(candidate)}));
  }
  await assert.rejects(fetchGiphyPreview({apiKey:KEY,permalink:URL,signal:new AbortController().signal,fetchImpl:async()=>new Response('unauthorized',{status:401})}));
  const aborted=new AbortController();aborted.abort();
  let called=false;
  await assert.rejects(fetchGiphyPreview({apiKey:KEY,permalink:URL,signal:aborted.signal,fetchImpl:async()=>{called=true;return response(item);}}));
  assert.equal(called,false);
});
