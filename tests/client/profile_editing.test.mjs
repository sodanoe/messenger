import {test} from 'node:test';
import assert from 'node:assert/strict';
import {profileValues,profileChanged,createProfileMutationGate} from '../../frontend/src/utils/profileEditing.js';

test('unchanged or whitespace-only name/status do not patch; clear status is a real change',()=>{
  const me={id:1,username:'Alice',status:'Available'};
  assert.deepEqual(profileValues(' Alice ',' Available '),{username:'Alice',status:'Available'});
  assert.equal(profileChanged(me,profileValues(' Alice ',' Available ')),false);
  assert.equal(profileChanged(me,profileValues('Alice','')),true);
  assert.equal(profileChanged(me,profileValues('Bob','Available')),true);
  assert.equal(profileChanged({id:1,username:'Alice',status:null},profileValues('Alice',' ')),false);
  assert.equal(profileChanged(null,profileValues('Alice','changed')),false);
});

test('one own profile mutation across panel remount, stale session cannot start or finish newer operation',()=>{
  let session={session:1,userId:7};
  const gate=createProfileMutationGate(()=>session);
  const notices=[];
  const unsubscribe=gate.subscribe(()=>notices.push(gate.busy(session)));
  const old=gate.begin('avatar',session);
  assert.ok(old.isCurrent());
  assert.equal(gate.busy(session),'avatar');
  assert.equal(gate.begin('profile',session),null);
  const stale=session;
  session={session:2,userId:8};
  assert.equal(old.isCurrent(),false);
  assert.equal(gate.busy(session),null);
  assert.equal(gate.begin('avatar',stale),null);
  const current=gate.begin('profile',session);
  assert.ok(current.isCurrent());
  old.finish();
  assert.equal(gate.busy(session),'profile');
  current.finish();
  assert.equal(gate.busy(session),null);
  assert.deepEqual(notices,['avatar','profile',null]);
  unsubscribe();
  const next=gate.begin('avatar',session);
  assert.ok(next.isCurrent());
  session={session:3,userId:8};
  assert.equal(next.isCurrent(),false,'same account different session is stale');
  next.finish();
});
