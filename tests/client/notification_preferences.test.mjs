import {test} from 'node:test';
import assert from 'node:assert/strict';
import {chatMuted, notificationLevel, shouldNotify, legacyAccountLevel, legacyChatMuted} from '../../frontend/src/utils/notificationPreferences.js';

const me = {id:7,notification_level:null};
const group = {id:12,type:'group',notifications_muted:null};
const direct = {id:13,type:'direct',notifications_muted:null};
const store = entries => ({getItem:key=>entries[key] ?? null});

test('server preference overrides legacy settings, explicit false is not unset',()=>{
  const storage=store({'notifications:7':'off','muted:7:12':'yes','muted:7:13':'no','notifications:8':'on'});
  assert.equal(legacyAccountLevel(7,storage),'off');
  assert.equal(legacyChatMuted(7,12,storage),true);
  assert.equal(legacyChatMuted(7,13,storage),false);
  assert.equal(notificationLevel(me,storage),'off');
  assert.equal(notificationLevel({...me,notification_level:'all'},storage),'all');
  assert.equal(chatMuted(me,group,storage),true);
  assert.equal(chatMuted(me,{...group,notifications_muted:false},storage),false);
  assert.equal(chatMuted({id:8},group,storage),false);
});

test('mentions mode includes personal messages; mute and off suppress only alerts',()=>{
  const storage=store({});
  const mentions={...me,notification_level:'mentions'};
  assert.equal(shouldNotify(mentions,group,false,storage),false);
  assert.equal(shouldNotify(mentions,group,true,storage),true);
  assert.equal(shouldNotify(mentions,direct,false,storage),true);
  assert.equal(shouldNotify(mentions,{...direct,notifications_muted:true},true,storage),false);
  assert.equal(shouldNotify({...me,notification_level:'off'},direct,true,storage),false);
  assert.equal(shouldNotify(me,group,false,storage),true);
  assert.equal(shouldNotify(null,group,true,storage),false);
  assert.equal(notificationLevel(me,{getItem(){throw Error('disabled');}}),'all');
});
