import { test } from 'node:test';
import assert from 'node:assert/strict';
import { readFormattingPreference, writeFormattingPreference, subscribeFormattingPreference } from '../../frontend/src/utils/formattingPreference.js';

test('toolbar is hidden by default and preference is account-scoped, not a draft',()=>{
  const values=new Map();
  const storage={getItem:key=>values.get(key),setItem:(key,value)=>values.set(key,value)};
  let notifications=0;
  const unsubscribe=subscribeFormattingPreference(()=>notifications++);
  assert.equal(readFormattingPreference(11,storage),false);
  assert.equal(readFormattingPreference(null,storage),false);
  writeFormattingPreference(11,true,storage);
  assert.equal(readFormattingPreference(11,storage),true);
  assert.equal(readFormattingPreference(12,storage),false);
  writeFormattingPreference(12,true,storage);
  writeFormattingPreference(11,false,storage);
  assert.equal(readFormattingPreference(12,storage),true);
  assert.equal(readFormattingPreference(11,storage),false);
  writeFormattingPreference(null,true,storage);
  assert.deepEqual([...values],[['messenger:formatting-open:11','false'],['messenger:formatting-open:12','true']]);
  assert.equal(notifications,3);
  unsubscribe();
  writeFormattingPreference(12,false,storage);
  assert.equal(notifications,3);
});

test('blocked storage keeps a reversible in-memory preference without crossing accounts',()=>{
  const denied={getItem:()=>{throw new Error('denied');},setItem:()=>{throw new Error('denied');}};
  assert.equal(readFormattingPreference(91,denied),false);
  writeFormattingPreference(91,true,denied);
  assert.equal(readFormattingPreference(91,denied),true);
  assert.equal(readFormattingPreference(92,denied),false);
  writeFormattingPreference(91,false,denied);
  assert.equal(readFormattingPreference(91,denied),false);
});
