import { test } from 'node:test';
import assert from 'node:assert/strict';
import { createDraftStorage } from '../../frontend/src/utils/draftStorage.js';

function memoryStorage() {
  const data = new Map();
  return {
    get length() { return data.size; },
    key: index => [...data.keys()][index] ?? null,
    getItem: key => data.get(key) ?? null,
    setItem: (key,value) => data.set(key,String(value)),
    removeItem: key => data.delete(key),
  };
}
const create = storage => createDraftStorage({getStorage:()=>storage,delay:60000});

test('text-only keys retain independent chats, virtual direct and thread drafts across reload', () => {
  const storage = memoryStorage();
  const session = create(storage);
  assert.deepEqual(session.open(7),{drafts:{},threadDrafts:{}});
  session.write(7,'chat',12,'one');
  session.write(7,'chat',13,'two');
  session.write(7,'chat',-24,'first DM');
  session.write(7,'thread','12:80','reply');
  session.write(7,'thread','12:81','other reply');
  session.write(7,'thread','12:directory','invalid');
  session.write(7,'chat','__proto__','invalid');
  session.write(8,'chat',12,'wrong user');
  assert.equal(session.flush(),true);
  const reload = create(storage);
  assert.deepEqual(reload.open(7),{drafts:{12:'one',13:'two','-24':'first DM'},threadDrafts:{'12:80':{content:'reply'},'12:81':{content:'other reply'}}});
  // Clearing one key is immediate and does not erase the other tab's drafts.
  reload.write(7,'chat',12,'');
  reload.write(7,'thread','12:80','');
  assert.deepEqual(create(storage).open(7),{drafts:{13:'two','-24':'first DM'},threadDrafts:{'12:81':{content:'other reply'}}});
});

test('account change purges previous drafts and rejects stale-tab flushes', () => {
  const storage = memoryStorage();
  storage.setItem('theme','dark');
  const old = create(storage);
  old.open(7);
  old.write(7,'chat',12,'private');
  old.flush();
  old.write(7,'chat',13,'queued');
  const next = create(storage);
  assert.deepEqual(next.open(8),{drafts:{},threadDrafts:{}});
  assert.equal(old.flush(),false);
  next.write(8,'chat',12,'new owner');
  next.flush();
  old.purge(7);
  assert.equal(storage.getItem('theme'),'dark');
  assert.deepEqual(create(storage).open(8),{drafts:{12:'new owner'},threadDrafts:{}});
  next.purge(8);
  assert.deepEqual(create(storage).open(8),{drafts:{},threadDrafts:{}});
  assert.equal(storage.getItem('theme'),'dark');
});

test('a same-account login after logout starts a fresh generation', () => {
  const storage = memoryStorage();
  const old = create(storage);
  old.open(7);
  old.write(7,'chat',12,'old pending');
  // Another tab logs out and logs back into the same account.
  const login = create(storage);
  login.purgeStored();
  login.open(7);
  login.write(7,'chat',12,'new session');
  login.flush();
  assert.equal(old.flush(),false);
  old.purge(7);
  assert.deepEqual(create(storage).open(7).drafts,{12:'new session'});
});

test('membership pruning drops pending writes and persisted threads for departed chats', () => {
  const storage = memoryStorage();
  const session = create(storage);
  session.open(7);
  session.write(7,'chat',12,'departed');
  session.write(7,'thread','12:80','departed thread');
  session.write(7,'chat',13,'retained');
  session.write(7,'chat',-24,'new direct');
  session.flush();
  session.write(7,'chat',12,'pending departed');
  session.prune(7,new Set([13]));
  assert.equal(session.flush(),true);
  assert.deepEqual(create(storage).open(7),{drafts:{13:'retained','-24':'new direct'},threadDrafts:{}});
});

test('storage errors and oversized text fail safely without silently truncating', () => {
  const storage = memoryStorage();
  let errors = 0;
  const session = createDraftStorage({getStorage:()=>storage,delay:60000,onError:()=>errors++});
  session.open(7);
  session.write(7,'chat',12,'old');
  session.flush();
  session.write(7,'chat',12,'a'.repeat(65537));
  assert.equal(session.flush(),false);
  assert.equal(errors,1);
  assert.deepEqual(create(storage).open(7),{drafts:{},threadDrafts:{}});
  const set = storage.setItem;
  storage.setItem = () => { throw new Error('quota'); };
  session.write(7,'chat',12,'unsaved');
  assert.equal(session.flush(),false);
  assert.equal(errors,2);
  storage.setItem = set;
  session.write(7,'chat',12,'recovered');
  assert.equal(session.flush(),true);
  assert.deepEqual(create(storage).open(7).drafts,{12:'recovered'});
  const disabled = createDraftStorage({getStorage:()=>{throw new Error('disabled');}});
  assert.deepEqual(disabled.open(7),{drafts:{},threadDrafts:{}});
  assert.equal(disabled.flush(),false);
});
