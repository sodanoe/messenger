import {test} from 'node:test';
import assert from 'node:assert/strict';
import {readFile} from 'node:fs/promises';
import {canonicalizeRich,canonicalStringify,safeRichHref,richRenderable,richQuote,normalizePastedText,blankRich} from '../../frontend/src/utils/richContent.js';
import {richToPM,pmToRich} from '../../frontend/src/utils/richProseMirror.js';
import {richRenderPlan} from '../../frontend/src/utils/richRenderPlan.js';

const fixture=JSON.parse(await readFile(new URL('../fixtures/rich_v1.json',import.meta.url),'utf8'));
for(const row of fixture.valid)test('rich-v1 shared valid fixture: '+row.name,()=>{
  const {doc,content}=canonicalizeRich(row.input);
  assert.deepEqual(doc,row.canonical);
  assert.equal(content,row.projection);
  const roundtrip=pmToRich(richToPM(doc));
  assert.deepEqual(roundtrip,{doc,content});
  assert.equal(canonicalStringify(roundtrip.doc),canonicalStringify(doc));
});
for(const row of fixture.invalid)test('rich-v1 shared invalid fixture: '+row.name,()=>{
  assert.throws(()=>canonicalizeRich(row.input));
});
const run=(text,marks=[])=>({text,marks});
const para=(...runs)=>({type:'paragraph',runs});
const doc=(...blocks)=>({blocks});
test('limits counted before canonical merge and Unicode scalar/byte limits remain distinct',()=>{
  assert.equal(canonicalizeRich(doc(para(run('👩'.repeat(32768))))).content.length,65536);
  assert.throws(()=>canonicalizeRich(doc(para(run('👩'.repeat(32769))))));
  assert.throws(()=>canonicalizeRich(doc(para(...Array.from({length:1025},()=>run(''))))));
  assert.throws(()=>canonicalizeRich(doc(...Array.from({length:257},()=>para()))));
  const links=Array.from({length:129},()=>run('',[{type:'link',href:'https://example.invalid'}]));
  assert.throws(()=>canonicalizeRich(doc(para(...links))));
  assert.throws(()=>canonicalizeRich(doc(para(run('\ud800')))));
  assert.throws(()=>canonicalizeRich(doc(para(run('x',[{type:'link',href:'https://x.invalid',title:'\n'}])))));
  assert.deepEqual(canonicalizeRich(blankRich()).doc,blankRich());
});
test('URL allowlist preserves raw, rejects repair, dangerous schemes, credentials and controls',()=>{
  for(const href of ['HTTPS://Example.invalid/path?q=1','https://[::1]:443/a','mailto:a@b.invalid?subject=ok'])assert.equal(safeRichHref(href),href);
  for(const href of ['https:///evil.invalid','http:evil.invalid','https://user@evil.invalid','//evil.invalid','https://a.invalid:65536','https://a.invalid\\x','https://a.invalid/\u202e','mailto://evil.invalid','mailto:?subject=x','mailto:a@b.invalid?subject=x%0A','javascript:alert(1)','data:text/html,x','https:// a.invalid','http://xn--ls8h'])assert.equal(safeRichHref(href),null);
  assert.equal(normalizePastedText('a\r\nb\rc'),'a\nb\nc');
});
test('projection mismatch and corrupt doc render literal fallback, quote scalar truncation',()=>{
  assert.equal(richRenderable({content_format:'rich-v1',content:'other',rich_content:doc(para(run('**literal**')))}),null);
  assert.equal(richRenderable({content_format:'rich-v1',content:'literal',rich_content:{blocks:[{type:'html',html:'<img>'}]}}),null);
  assert.deepEqual(richQuote({content_format:'rich-v1',content:'🛰'.repeat(120)+'end'}),{content:'🛰'.repeat(120),content_format:'rich-v1'});
});
test('renderer maps server mention and search across marks/scalars, never guesses code/link recipients',()=>{
  const input=doc(para(run('👩 @us'),run('er_name',[{type:'bold'}]),run(' '),run('@fake',[{type:'code'}]),run(' '),run('@other',[{type:'link',href:'https://x.invalid'}])));
  const plan=richRenderPlan(input,{query:'user_name',occurrences:[
    {block:0,item:null,start:2,end:12,kind:'user',username:'user_name',user_id:2},
    {block:0,item:null,start:13,end:18,kind:'user',username:'fake',user_id:3},
    {block:0,item:null,start:19,end:25,kind:'user',username:'other',user_id:4},
  ]});
  assert.equal(plan[0].segments.filter(x=>x.mention).map(x=>x.text).join(''),'@user_name');
  assert.equal(plan[0].segments.filter(x=>x.highlight).map(x=>x.text).join(''),'user_name');
  assert.ok(plan[0].segments.some(x=>x.marks.some(m=>m.type==='bold')));
  assert.equal(richRenderPlan(input)[0].segments.filter(x=>x.mention).length,0);
});
test('custom emoji renders once across safe marks, arbitrary asset URLs and code/link suppressed',()=>{
  const input=doc(para(run(':sm'),run('ile:',[{type:'italic'}]),run(' :smile: ',[{type:'code'}]),run(':external:')));
  const plan=richRenderPlan(input,{customEmojis:[{shortcode:'smile',url:'/media/emojis/1.webp'},{shortcode:'external',url:'https://example.invalid/a'}]});
  assert.equal(plan[0].segments.filter(x=>x.emojiUrl).length,1);
  assert.equal(plan[0].segments.map(x=>x.text).join(''),':smile: :smile: :external:');
});
test('PM converter rejects unknown node, extra attrs, nested lists and code-block marks',()=>{
  for(const invalid of [
    {type:'doc',content:[{type:'heading',content:[]}]},
    {type:'doc',content:[{type:'paragraph',attrs:{class:'x'}}]},
    {type:'doc',content:[{type:'bullet_list',content:[{type:'list_item',content:[{type:'paragraph'},{type:'paragraph'}]}]}]},
    {type:'doc',content:[{type:'code_block',content:[{type:'text',text:'x',marks:[{type:'bold'}]}]}]},
  ])assert.throws(()=>pmToRich(invalid));
});
