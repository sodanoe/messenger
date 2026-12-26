import test from 'node:test';
import assert from 'node:assert/strict';
import { captureLocalVideo, posterPath, MAX_POSTER_BYTES } from '../../frontend/src/utils/videoPoster.js';

test('poster uses only a derived private video path and bounded local capture',async()=>{
  const attachment={name:'movie.MP4',url:'/media/2026/12/26/0123456789abcdef0123456789abcdef.bin',size:5000};
  assert.equal(posterPath(attachment),'/media/poster/2026/12/26/0123456789abcdef0123456789abcdef.bin');
  assert.equal(posterPath({...attachment,url:'https://example.test/a.mp4'}),null);
  assert.equal(posterPath({...attachment,name:'file.txt'}),null);
  assert.equal(MAX_POSTER_BYTES,65536);
  // A non-video/upload outside a browser does not attempt to decode or fetch.
  assert.equal(await captureLocalVideo({name:'file.txt',size:1000}),null);
  assert.equal(await captureLocalVideo({name:'movie.mp4',size:1000}),null);
});
