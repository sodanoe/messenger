import { test } from 'node:test';
import assert from 'node:assert/strict';
import { createRequire } from 'node:module';
import { canonicalizeRich,richImageAttachment,richReferencedAttachmentIds } from '../../frontend/src/utils/richContent.js';
import { richRenderPlan } from '../../frontend/src/utils/richRenderPlan.js';
import { richToPM,pmToRich } from '../../frontend/src/utils/richProseMirror.js';
import { createRichSchema } from '../../frontend/src/utils/richPMSchema.js';
import { insertRichImage,moveRichImage,updateRichImage,removeRichImage } from '../../frontend/src/utils/richPMImages.js';
const require=createRequire(new URL('../../frontend/package.json',import.meta.url));
const {Schema}=await import(new URL('./index.js','file://'+require.resolve('prosemirror-model')).href);
const {EditorState,TextSelection,NodeSelection}=await import(new URL('./index.js','file://'+require.resolve('prosemirror-state')).href);
const schema=createRichSchema(Schema);
const image=(id=42,attrs={})=>({type:'image',attachment_id:id,...attrs});
const paragraph=text=>({type:'paragraph',runs:text?[{text,marks:[]}]:[]});
const wire=(...blocks)=>({blocks});

test('image canonical defaults, explicit empty fields, strict limits and literal projection',()=>{
  const rich=canonicalizeRich(wire(paragraph('Before'),image(42,{alt:'@here',caption:'@channel\ncaption'}),paragraph('After')));
  assert.deepEqual(rich.doc.blocks[1],image(42,{size:'m',align:'center',alt:'@here',caption:'@channel\ncaption'}));
  assert.equal(rich.content,'Before\n[Image] @channel\ncaption\nAfter');
  assert.deepEqual(canonicalizeRich(wire(image(42,{alt:'',caption:''}))).doc.blocks[0],image(42,{size:'m',align:'center',alt:'',caption:''}));
  for(const block of [image('42'),image(0),image(2147483648),image(1.5),image(42,{size:'huge'}),image(42,{align:'bottom'}),image(42,{url:'https://example.invalid/x.png'}),image(42,{alt:'\n'}),image(42,{caption:'x'.repeat(1025)}),image(42,{alt:'x'.repeat(257)})]){
    assert.throws(()=>canonicalizeRich(wire(block)));
  }
  assert.throws(()=>canonicalizeRich(wire(image(),image())));
  assert.throws(()=>canonicalizeRich(wire(...Array.from({length:11},(_,i)=>image(i+1)))));
  assert.equal(canonicalizeRich(wire(...Array.from({length:10},(_,i)=>image(i+1)))).doc.blocks.length,10);
});

test('only authenticated message attachment IDs resolve, missing image leaves legacy display',()=>{
  const rich=canonicalizeRich(wire(image(42),image(43)));
  const message={content_format:'rich-v1',rich_content:rich.doc,content:rich.content,attachments:[
    {id:42,url:'/media/blobs/2026/12/30/abcd.jpg',original_name:'safe.jpg'},{id:43,url:'https://example.invalid/img.jpg'},
    {id:44,url:'/media/a/../b.jpg'},{id:45,url:'/media/b.bin'},{id:46,url:'/media/other.jpg'}]};
  assert.equal(richImageAttachment(message,42).original_name,'safe.jpg');
  for(const id of [43,44,45,999,'42'])assert.equal(richImageAttachment(message,id),null);
  assert.deepEqual([...richReferencedAttachmentIds(message)],[42]);
  assert.deepEqual([...richReferencedAttachmentIds({...message,content:'mismatch'})],[]);
  assert.deepEqual(richRenderPlan(rich.doc),rich.doc.blocks);
});

test('PM atom insertion splits text safely; move, edit, remove, no duplicate; exact roundtrip',()=>{
  const initial=wire(paragraph('beforeafter'));
  let state=EditorState.create({schema,doc:schema.nodeFromJSON(richToPM(initial))});
  const apply=tr=>state=state.apply(tr);
  apply(state.tr.setSelection(TextSelection.create(state.doc,7)));
  apply(insertRichImage(state,{attachment_id:42}));
  assert.deepEqual(pmToRich(state.doc).doc.blocks,[paragraph('before'),image(42,{size:'m',align:'center'}),paragraph('after')]);
  assert.equal(insertRichImage(state,{attachment_id:42}),null);
  apply(updateRichImage(state,42,{size:'full',align:'right',alt:'',caption:'Caption'}));
  assert.ok(state.selection instanceof NodeSelection);
  assert.equal(state.selection.node.attrs.size,'full');
  apply(moveRichImage(state,42,-1));
  assert.equal(pmToRich(state.doc).doc.blocks[0].attachment_id,42);
  assert.deepEqual(pmToRich(schema.nodeFromJSON(richToPM(pmToRich(state.doc).doc))),pmToRich(state.doc));
  apply(removeRichImage(state,42));
  assert.deepEqual(pmToRich(state.doc).doc.blocks,[paragraph('before'),paragraph('after')]);
});
test('image-only doc is safe to remove; append leaves an editable paragraph',()=>{
  let state=EditorState.create({schema,doc:schema.nodeFromJSON(richToPM(wire(image(42))))});
  state=state.apply(removeRichImage(state,42));
  assert.deepEqual(pmToRich(state.doc).doc,wire(paragraph('')));
  state=state.apply(insertRichImage(state,{attachment_id:43}));
  assert.equal(state.doc.lastChild.type.name,'paragraph');
  assert.equal(pmToRich(state.doc).doc.blocks.some(b=>b.attachment_id===43),true);
});

test('mixed rich clipboard keeps image order and styles only for staged IDs',async()=>{
  const {imageClipboardSlice,pasteImageClipboardSlice}=await import('../../frontend/src/utils/richPMImages.js');
  const {AllSelection}=await import(new URL('./index.js','file://'+require.resolve('prosemirror-state')).href);
  const input=wire(paragraph('start'),image(42,{caption:'x'}),{type:'paragraph',runs:[{text:'after',marks:[{type:'bold'}]}]});
  let source=EditorState.create({schema,doc:schema.nodeFromJSON(richToPM(input))});
  source=source.apply(source.tr.setSelection(new AllSelection(source.doc)));
  const slice=imageClipboardSlice(source);
  const destination=EditorState.create({schema,doc:schema.nodeFromJSON(richToPM(wire(paragraph(''))))});
  assert.equal(pasteImageClipboardSlice(destination,slice,()=>false),null);
  const result=destination.apply(pasteImageClipboardSlice(destination,slice,id=>id===42));
  assert.deepEqual(pmToRich(result.doc),canonicalizeRich(input));
});
