import test from 'node:test';
import assert from 'node:assert/strict';
import {scheduleDraft,scheduleWrite,parseTime,timeValue} from '../../frontend/src/utils/scheduleDraft.js';

test('daily schedule switch describes unsaved intent; hide retains independently editable overnight fields',()=>{
  const existing={start_minute:1320,end_minute:480,timezone:'Europe/Amsterdam'};
  const draft=scheduleDraft(existing,'UTC');
  assert.deepEqual(draft,{enabled:true,start:'22:00',end:'08:00',timezone:'Europe/Amsterdam'});
  const hidden={...draft,enabled:false};
  assert.deepEqual(scheduleWrite(hidden),{valid:true,value:null});
  assert.deepEqual(scheduleWrite({...hidden,enabled:true}),{valid:true,value:existing});
  assert.deepEqual(existing,{start_minute:1320,end_minute:480,timezone:'Europe/Amsterdam'});
  assert.deepEqual(scheduleDraft(null,'UTC'),{enabled:false,start:'22:00',end:'08:00',timezone:'UTC'});
});

test('native time values are exact 24-hour strings; validation preserves minutes and timezone',()=>{
  for(const [minutes,expected] of [[0,'00:00'],[60,'01:00'],[720,'12:00'],[1439,'23:59']]){
    assert.equal(timeValue(minutes),expected);assert.equal(parseTime(expected),minutes);
  }
  for(const invalid of ['','24:00','12:60','1:00','10:00 PM','00:00\n']) assert.equal(parseTime(invalid),null);
  const draft={enabled:true,start:'22:00',end:'08:00',timezone:' Europe/Amsterdam '};
  assert.deepEqual(scheduleWrite(draft),{valid:true,value:{start_minute:1320,end_minute:480,timezone:'Europe/Amsterdam'}});
  for(const change of [{end:'22:00'},{start:''},{timezone:' '}]) assert.deepEqual(scheduleWrite({...draft,...change}),{valid:false});
});
