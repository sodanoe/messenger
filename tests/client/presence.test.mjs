import {test} from 'node:test';
import assert from 'node:assert/strict';
import {formatLastActivity} from '../../frontend/src/utils/presence.js';

test('last seen formats local time, dates and unknown values', () => {
  const now = new Date(2026,11,25,20,0);
  assert.deepEqual(formatLastActivity(new Date(2026,11,25,19,40).toISOString(),'ru',now),{today:true,time:'19:40'});
  const earlier = formatLastActivity(new Date(2026,11,24,18,30).toISOString(),'en',now);
  assert.equal(earlier.today,false);
  assert.match(earlier.time,/24 Dec, 18:30/);
  assert.equal(formatLastActivity(null,'en',now),null);
  assert.equal(formatLastActivity('invalid','en',now),null);
});
