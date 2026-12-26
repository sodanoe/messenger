import assert from 'node:assert/strict';
import test from 'node:test';
import { visualMarkdownRanges } from '../../frontend/src/utils/messageMarkup.js';
import { singleChange, setComposerComposing, isComposerComposing } from '../../frontend/src/utils/composerInput.js';

function styles(text){return visualMarkdownRanges(text).filter(r=>r.style).map(r=>[r.style,text.slice(r.from,r.to)]);}
function hidden(text){return visualMarkdownRanges(text).filter(r=>r.hide).map(r=>text.slice(r.from,r.to));}

test('visual projection uses exactly the renderer-validated Markdown offsets',()=>{
  const text='Before **_~~🐭важно~~_** and `let x=1`';
  assert.deepEqual(styles(text),[['del','🐭важно'],['em','~~🐭важно~~'],['strong','_~~🐭важно~~_'],['code','let x=1']]);
  assert.deepEqual(hidden(text),['~~','~~','_','_','**','**','`','`']);
  for(const r of visualMarkdownRanges(text))assert(r.from>=0&&r.to<=text.length&&r.from<r.to);
});

test('links render a styled label, source remains accessible, unsafe links are literal',()=>{
  const text='[**Ссылка**](https://example.test/a_(b) "tip")';
  assert.deepEqual(styles(text),[['link','**Ссылка**'],['strong','Ссылка']]);
  assert.deepEqual(hidden(text),['[','](https://example.test/a_(b) "tip")','**','**']);
  for(const literal of ['[x](javascript:alert(1))','[x](https://)','![img](https://example.test/x)', '<img src="x" onerror="alert(1)">','file_one_two','@{user *one*}', '**незакрыто','`**code']) {
    assert.equal(visualMarkdownRanges(literal).length,0,literal);
  }
  assert.deepEqual(styles('https://example.test/a'),[['link','https://example.test/a']]);
});

test('lists and fenced or incomplete code preserve source; no extra parsing inside a fence',()=>{
  const text='- **one**\n4. two\n```js\n**literal**\n```\n_три_';
  assert.deepEqual(styles(text),[['listMarker','- '],['strong','one'],['listMarker','4. '],['block','```js\n**literal**\n```'],['em','три']]);
  assert.deepEqual(hidden(text),['**','**','_','_']);
  assert.deepEqual(styles('```js\n**literal**'),[['block','```js\n**literal**']]);
  assert.deepEqual(visualMarkdownRanges('x'.repeat(65537)),[]);
});

test('editor transactions keep unchanged source, raw UTF-16 offsets and exact output',()=>{
  for(const [old,next] of [
    ['plain 🐭','**plain 🐭**'],['**plain**','plain'],['before _x_ after','before _y_ after'],
    ['😀','😃'],['before',''],['','new\nline'],['same','same'],
    ['[x](https://a.test)','[x](https://b.test)'],
  ]){
    const change=singleChange(old,next);
    assert.equal(old.slice(0,change.from)+change.insert+old.slice(change.to),next);
  }
});

test('composition guard is local to each input object and respects the visual adapter',()=>{
  const text={}, other={};
  setComposerComposing(text,true);
  assert.equal(isComposerComposing(text),true);
  assert.equal(isComposerComposing(other),false);
  setComposerComposing(text,false);
  assert.equal(isComposerComposing(text),false);
  assert.equal(isComposerComposing({isComposing:()=>true}),true);
});
