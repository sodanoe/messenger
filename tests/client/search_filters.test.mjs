import {test} from 'node:test';
import assert from 'node:assert/strict';
import {localDateBoundary, buildSearchFilters} from '../../frontend/src/utils/searchFilters.js';

test('date filters represent local inclusive/exclusive boundaries including DST',()=>{
  const original=process.env.TZ;
  try {
    process.env.TZ='Europe/Amsterdam';
    assert.equal(localDateBoundary('2026-03-29'),'2026-03-28T23:00:00.000Z');
    assert.equal(localDateBoundary('2026-03-29',true),'2026-03-29T22:00:00.000Z');
    assert.equal(localDateBoundary('2026-02-30'),null);
    assert.deepEqual(buildSearchFilters({sender:' @Alice ',from:'2026-03-29',to:'2026-03-29',attachment:'file'}),{
      filters:{sender:'Alice',since:'2026-03-28T23:00:00.000Z',until:'2026-03-29T22:00:00.000Z',attachment:'file'},invalid:false
    });
    assert.equal(buildSearchFilters({from:'2026-04-04',to:'2026-04-03'}).invalid,true);
    assert.deepEqual(buildSearchFilters({}),{filters:{},invalid:false});
  } finally { if (original===undefined) delete process.env.TZ; else process.env.TZ=original; }
});
