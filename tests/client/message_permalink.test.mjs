import {test} from 'node:test';
import assert from 'node:assert/strict';
import {parseMessagePermalink, messagePermalink} from '../../frontend/src/utils/messagePermalink.js';

test('message permalink contains only origin and bounded message coordinates', () => {
  const url = messagePermalink(42,123,'https://messenger.example:8443/anything?token=never');
  assert.equal(url,'https://messenger.example:8443/#message/42/123');
  assert.deepEqual(parseMessagePermalink(new URL(url).hash),{chatId:42,messageId:123});
  assert.deepEqual(parseMessagePermalink('#message/2147483647/1'),{chatId:2147483647,messageId:1});
  for (const hash of ['#message/0/1','#message/1/0','#message/-1/2','#message/01/2',
    '#message/2147483648/2','#message/1/99999999999','#message/1/2/3','#message/1/%32',
    '#message/1/2?token=x','#message/1/2\n','#message//2','#other/1/2']) {
    assert.equal(parseMessagePermalink(hash),null,hash);
  }
  assert.throws(() => messagePermalink(1,0,'https://example.test'));
  assert.throws(() => messagePermalink(1,2147483648,'https://example.test'));
});
