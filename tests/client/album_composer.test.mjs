import {test} from 'node:test';
import assert from 'node:assert/strict';
import {setup} from './support.mjs';
const plain=value=>JSON.parse(JSON.stringify(value));
const image=(id)=>({id,url:'/media/'+id+'.png',image:true});
const file=(id)=>({name:id+'.png',type:'image/png',size:1,id});
const deps={
  isImageUpload:f=>f.type.startsWith('image/'),
  checkUploadPolicy:async()=>({max_upload_bytes:100}),
  uploadMedia:async f=>image(f.id),
};
test('album batch preserves order, deduplication, and old single attachment shape',async()=>{
  const env=await setup();
  const {uploadMediaBatch}=await env.load('services/uploadMediaBatch.js');
  const {mediaReference,removeMediaItem,moveMediaItem}=await env.load('utils/pendingMedia.js');
  const one=await uploadMediaBatch([file(1)],null,()=>true,deps);
  assert.equal(one.id,1);
  const album=await uploadMediaBatch([file(3),file(2),file(1)],one,()=>true,deps);
  assert.deepEqual(plain(mediaReference(album)),[1,3,2]);
  assert.deepEqual(plain(mediaReference(removeMediaItem(album,3))),[1,2]);
  assert.deepEqual(plain(mediaReference(moveMediaItem(album,3,-1))),[3,1,2]);
  assert.equal(moveMediaItem(album,1,-1),album);
  assert.equal(moveMediaItem(album,2,1),album);
  assert.deepEqual(plain(mediaReference(album)),[1,3,2]);
});
test('album preflight cap, mixed kinds, failure and scope change preserve original staging',async()=>{
  const env=await setup();
  const {uploadMediaBatch}=await env.load('services/uploadMediaBatch.js');
  let uploads=0;
  let staged=image(1);
  const counted={...deps,uploadMedia:async f=>{uploads++;return image(f.id);}};
  await assert.rejects(uploadMediaBatch(Array.from({length:10},(_,i)=>file(i+2)),staged,()=>true,counted));
  await assert.rejects(uploadMediaBatch([file(2),{name:'a.txt',type:'text/plain'}],staged,()=>true,counted));
  assert.equal(uploads,0);
  await assert.rejects(uploadMediaBatch([file(2),file(3)],staged,()=>true,{...deps,uploadMedia:async f=>{if(f.id===3)throw new Error('test failure');return image(f.id);}}),/test failure/);
  assert.equal(staged.id,1);
  let current=true;
  await assert.rejects(uploadMediaBatch([file(2),file(3)],staged,()=>current,{...deps,uploadMedia:async f=>{current=false;return image(f.id);}}));
});
test('DM, chat, thread and rich sends project ordered media_ids without media_id and retry keeps identity',async()=>{
  const env=await setup(()=>Response.json({id:21}));
  const {newRequest,postMessage,postDirectMessage}=await env.load('services/sendMessage.js');
  const {newRichRequest,postRichMessage,postRichDirectMessage}=await env.load('services/richMessages.js');
  const {blankRich}=await env.load('utils/richContent.js');
  const ids=[8,5,7];
  const a=newRequest('album',ids,null);
  assert.equal(newRequest('album',[...ids],null,a).client_id,a.client_id);
  assert.notEqual(newRequest('album',[7,5,8],null,a).client_id,a.client_id);
  await postMessage(22,'album',ids,null,a.client_id,19);
  await postDirectMessage(9,'album',ids,a.client_id);
  const rich=newRichRequest(blankRich(),ids,null);
  assert.equal(newRichRequest(blankRich(),[...ids],null,rich).client_id,rich.client_id);
  await postRichMessage(22,rich);
  await postRichDirectMessage(9,rich);
  const calls=env.calls.filter(call=>call.opts.method==='POST');
  assert.equal(calls.length,4);
  for(const call of calls){
    const body=JSON.parse(call.opts.body);
    assert.deepEqual(body.media_ids,ids);
    assert.ok(!Object.hasOwn(body,'media_id'));
  }
});
