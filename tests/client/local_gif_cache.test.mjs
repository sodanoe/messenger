import test from 'node:test';
import assert from 'node:assert/strict';
import { localGifEvictions, rankLocalGifs, GIF_CACHE_COUNT } from '../../frontend/src/utils/localGifCache.js';

const row = (id, uses, lastUsed, size = 1) => ({ id, uses, lastUsed, blob: { size } });
test('rank by frequency then last use, stable ties', () => {
  const values = [row('c', 3, 10), row('b', 1, 100), row('a', 3, 10), row('d', 3, 8)];
  assert.deepEqual(rankLocalGifs(values).map(x => x.id), ['a','c','d','b']);
  assert.equal(values[0].id, 'c');
});
test('new file is retained; count evicts least frequently selected', () => {
  const rows = Array.from({length:GIF_CACHE_COUNT+1}, (_,i) => row(String(i), i, i));
  assert.deepEqual(localGifEvictions(rows, '0'), ['1']);
});
test('total byte budget applies even with fewer than twenty entries', () => {
  const rows = [row('popular', 30, 2, 8),row('small', 4, 1, 3),row('newest',0,3,5)];
  assert.deepEqual(localGifEvictions(rows, 'newest', 20, 10), ['popular']);
});
