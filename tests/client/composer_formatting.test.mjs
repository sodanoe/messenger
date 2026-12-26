import { test } from 'node:test';
import assert from 'node:assert/strict';
import { formatSelection } from '../../frontend/src/utils/composerFormatting.js';
import { inlineTokens, messageBlocks, splitCodeBlocks } from '../../frontend/src/utils/messageMarkup.js';

const format = (text, action, from=0, to=text.length) => formatSelection(text, from, to, action);

test('inline actions preserve surrounding source and Unicode selection', () => {
  const text = 'before 🐭важно after';
  const start = text.indexOf('🐭');
  const end = text.indexOf(' after');
  const next = format(text, 'bold', start, end);
  assert.equal(next.value, 'before **🐭важно** after');
  assert.equal(next.value.slice(next.start,next.end),'🐭важно');
  assert.deepEqual(format(next.value, 'bold', next.start, next.end), {value:text,start,end});
  assert.equal(inlineTokens(next.value)[1].type, 'strong');
  assert.equal(format('важно', 'italic').value, '_важно_');
  assert.equal(format('важно', 'strike').value, '~~важно~~');
  assert.equal(format(' @here ', 'code').value, ' `@here` ');
});

test('empty and whitespace selections set a caret inside markers', () => {
  assert.deepEqual(format('a ', 'bold', 2, 2),{value:'a ****',start:4,end:4});
  assert.deepEqual(format('  ', 'italic'),{value:'  __',start:3,end:3});
  assert.equal(format('  hello  ', 'bold').value,'  **hello**  ');
  assert.equal(format('**hello**', 'bold').value,'hello');
});

test('multiline formatting, lists and code blocks render supported Markdown', () => {
  const bold = format('one\n\ntwo', 'bold');
  assert.equal(bold.value,'**one**\n\n**two**');
  const list = format('one\ntwo', 'ol');
  assert.equal(list.value,'1. one\n2. two');
  assert.deepEqual(messageBlocks(list.value),[{type:'ol',lines:['one','two'],start:1}]);
  assert.equal(format(list.value,'ol').value,'one\ntwo');
  assert.equal(format(list.value,'ul').value,'- one\n- two');
  assert.equal(format('one\ntwo','ul',0,4).value,'- one\ntwo');
  const fenced = format('a\nb','code');
  assert.deepEqual(splitCodeBlocks(fenced.value),[{type:'code',lang:'',content:'a\nb'}]);
  assert.equal(fenced.value.slice(fenced.start,fenced.end),'a\nb');
  assert.equal(format('```unsafe```','block').value,'```unsafe```');
});

test('link tool selects URL or label and does not inject HTML', () => {
  const link = format(' label ', 'link');
  assert.equal(link.value,' [label](https://) ');
  assert.equal(link.value.slice(link.start,link.end),'https://');
  const filled = link.value.slice(0, link.start)+'https://example.test/a'+link.value.slice(link.end);
  assert.equal(inlineTokens(filled)[1].href,'https://example.test/a');
  const empty = format('','link');
  assert.equal(empty.value.slice(empty.start,empty.end),'link text');
  assert.equal(format('[nested]', 'link').value,'[nested]');
});
