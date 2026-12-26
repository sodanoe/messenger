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

test('all style orders stack and any selected inner style can be toggled off',()=>{
  const orders=[['bold','italic','strike'],['bold','strike','italic'],['italic','bold','strike'],
    ['italic','strike','bold'],['strike','bold','italic'],['strike','italic','bold']];
  const tags={bold:'strong',italic:'em',strike:'del'};
  for(const order of orders){
    let state={value:'пример',start:0,end:6};
    for(const action of order) state=formatSelection(state.value,state.start,state.end,action);
    let node=inlineTokens(state.value)[0];
    for(const action of order) {assert.equal(node.type,tags[action]); node=node.children[0];}
    assert.equal(node,'пример');
    const without=formatSelection(state.value,state.start,state.end,order[0]);
    assert.equal(without.value.slice(without.start,without.end),'пример');
    assert.equal(inlineTokens(without.value)[0].type,tags[order[1]]);
  }
});

test('link tool selects the existing URL from a label or whole link without changing the title',()=>{
  const source='**_~~[label](https://ya.ru/ "https://ya.ru/")~~_**';
  const from=source.indexOf('label'),to=from+5;
  const selection=formatSelection(source,from,to,'link');
  assert.equal(selection.value,source);
  assert.equal(source.slice(selection.start,selection.end),'https://ya.ru/');
  const updated=source.slice(0,selection.start)+'https://example.test/a'+source.slice(selection.end);
  assert.ok(updated.includes('(https://example.test/a "https://ya.ru/")'));
  const formatted=formatSelection(source,selection.start,selection.end,'bold');
  assert.equal(formatted.value,source.slice(2,-2));
  const plain='[label](https://ya.ru/)';
  const url=plain.indexOf('https');
  assert.equal(formatSelection(plain,url,plain.length-1,'bold').value,'**'+plain+'**');
});
