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

test('temporary DND suppresses all notifications, expires using server clock and preserves preference', async ()=>{
  const {dndActive} = await import('../../frontend/src/utils/notificationPreferences.js');
  const now=Date.now();
  const active={...me,notification_level:'all',dnd_until:new Date(now+60_000).toISOString(),dnd_clock_offset_ms:0};
  assert.equal(shouldNotify(active,group,true,store({})),false);
  assert.equal(shouldNotify(active,direct,true,store({})),false);
  assert.equal(notificationLevel(active,store({})),'all');
  assert.equal(dndActive(active,now+59_999),true);
  assert.equal(dndActive(active,now+60_000),false);
  const ahead={...active,dnd_clock_offset_ms:120_000};
  assert.equal(dndActive(ahead,now),false);
  assert.equal(shouldNotify(ahead,direct,false,store({})),true);
  assert.equal(shouldNotify({...active,dnd_until:null},group,true,store({})),true);
});


test('daily DND handles start/end and overnight boundaries, DST repeats and skips, independent timer',async ()=>{
  const {scheduledDndActive,dndActive,temporaryDndActive,sameDndSchedule}=await import('../../frontend/src/utils/notificationPreferences.js');
  const account=(start,end,timezone='UTC',extra={})=>({...me,dnd_schedule:{start_minute:start,end_minute:end,timezone},...extra});
  const night=account(22*60,8*60);
  const at=(a,instant)=>scheduledDndActive(a,Date.parse(instant));
  assert.equal(at(night,'2026-12-26T21:59:59Z'),false);
  assert.equal(at(night,'2026-12-26T22:00:00Z'),true);
  assert.equal(at(night,'2026-12-27T00:00:00Z'),true);
  assert.equal(at(night,'2026-12-27T07:59:59Z'),true);
  assert.equal(at(night,'2026-12-27T08:00:00Z'),false);
  const clock=account(22*60,8*60,'UTC',{dnd_clock_offset_ms:60_000});
  assert.equal(at(clock,'2026-12-26T21:59:00Z'),true);
  const spring=account(120,240,'America/New_York');
  assert.equal(at(spring,'2026-03-08T06:59:59Z'),false);
  assert.equal(at(spring,'2026-03-08T07:00:00Z'),true);
  assert.equal(at(spring,'2026-03-08T08:00:00Z'),false);
  const fall=account(60,120,'America/New_York');
  assert.equal(at(fall,'2026-11-01T05:30:00Z'),true);
  assert.equal(at(fall,'2026-11-01T06:30:00Z'),true);
  assert.equal(at(fall,'2026-11-01T07:00:00Z'),false);
  const now=Date.parse('2026-12-27T12:00:00Z');
  assert.equal(dndActive({...night,dnd_until:new Date(now+60000).toISOString()},now),true);
  assert.equal(temporaryDndActive(night,Date.parse('2026-12-27T00:00:00Z')),false);
  assert.equal(dndActive(night,Date.parse('2026-12-27T00:00:00Z')),true);
  assert.equal(at(account(0,1,'Not/AZone'),'2026-12-27T12:00:00Z'),true);
  assert.equal(sameDndSchedule(night.dnd_schedule,{...night.dnd_schedule}),true);
  assert.equal(sameDndSchedule(night.dnd_schedule,null),false);
});
