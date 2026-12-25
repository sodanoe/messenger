import {test} from 'node:test';
import assert from 'node:assert/strict';
import {setup} from './support.mjs';

test('file additions and deletions invalidate file list without treating files as images',async()=>{
  const env=await setup();
  env.get().setCurrentChat(env.group);
  const initial=env.get();
  env.get().addMessage({id:41,content:'file',media_url:'/media/file.bin',attachment:{name:'file.txt',size:10,url:'/media/file.bin'}});
  assert.equal(env.get().filesVersion,initial.filesVersion+1);
  assert.equal(env.get().galleryVersion,initial.galleryVersion);
  env.get().addMessage({id:42,content:'image',media_url:'/media/photo.webp'});
  assert.equal(env.get().filesVersion,initial.filesVersion+1);
  assert.equal(env.get().galleryVersion,initial.galleryVersion+1);
  env.get().addMessage({id:43,thread_root_id:41,attachment:{name:'thread.txt',size:10,url:'/media/thread.bin'}});
  assert.equal(env.get().filesVersion,initial.filesVersion+2);
  env.get().removeMessage(42);
  assert.equal(env.get().filesVersion,initial.filesVersion+2);
  env.get().removeMessage(43);
  assert.equal(env.get().filesVersion,initial.filesVersion+3);
});
