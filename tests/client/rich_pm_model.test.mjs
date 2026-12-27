import {test} from 'node:test';
import assert from 'node:assert/strict';
import {readFile} from 'node:fs/promises';
import {createRequire} from 'node:module';
import {createRichSchema} from '../../frontend/src/utils/richPMSchema.js';
import {richToPM,pmToRich} from '../../frontend/src/utils/richProseMirror.js';
import {toggleRichMark,richMarkState,selectionLink} from '../../frontend/src/utils/richPMCommands.js';
import {blankRich} from '../../frontend/src/utils/richContent.js';

// Client tests run from repository root; the production lock is frontend's.
const require=createRequire(new URL('../../frontend/package.json',import.meta.url));
const {Schema}=require('prosemirror-model');
const {EditorState,TextSelection,AllSelection}=require('prosemirror-state');
const {history,undo,redo}=require('prosemirror-history');
const {toggleMark}=require('prosemirror-commands');
const schema=createRichSchema(Schema);
const fixtures=JSON.parse(await readFile(new URL('../fixtures/rich_v1.json',import.meta.url),'utf8'));

test('real ProseMirror Schema/EditorState exact shared canonical roundtrip',()=>{
  for(const row of fixtures.valid){
    const pm=schema.nodeFromJSON(richToPM(row.input));pm.check();
    assert.deepEqual(pmToRich(pm),{doc:row.canonical,content:row.projection},row.name);
  }
  assert.throws(()=>schema.nodeFromJSON({type:'doc',content:[{type:'ordered_list',attrs:{start:0},content:[]}]}).check());
});

test('native stored marks keep typed whitespace, nested style and history',()=>{
  let state=EditorState.create({schema,doc:schema.nodeFromJSON(richToPM(blankRich())),plugins:[history()]});
  const dispatch=tr=>state=state.apply(tr);
  const toggle=type=>assert.ok(toggleRichMark(state,dispatch,schema.marks[type]));
  toggle('bold');dispatch(state.tr.insertText('bold '));dispatch(state.tr.insertText('more'));
  assert.deepEqual(pmToRich(state.doc).doc,{blocks:[{type:'paragraph',runs:[{text:'bold more',marks:[{type:'bold'}]}]}]});
  toggle('bold');toggle('italic');dispatch(state.tr.insertText(' italic '));
  const end=state.doc.content.size-1;
  dispatch(state.tr.setSelection(TextSelection.create(state.doc,end-7,end)));
  toggle('strike');toggle('code');
  const combined=pmToRich(state.doc).doc.blocks[0].runs.at(-1);
  assert.ok(combined.text.endsWith(' '));
  assert.deepEqual(combined.marks,[{type:'italic'},{type:'strike'},{type:'code'}]);
  assert.equal(richMarkState(state,schema.marks.link).enabled,false);
  const prior=pmToRich(state.doc);
  assert.ok(undo(state,dispatch));assert.ok(redo(state,dispatch));
  assert.deepEqual(pmToRich(state.doc),prior);
});

test('regression: default PM strips selection edge whitespace, custom command retains explicitly selected spaces',()=>{
  const rich={blocks:[{type:'paragraph',runs:[{text:' x ',marks:[]}]}]};
  let state=EditorState.create({schema,doc:schema.nodeFromJSON(richToPM(rich))});
  state=state.apply(state.tr.setSelection(TextSelection.create(state.doc,1,4)));
  let defaultState=state;
  toggleMark(schema.marks.bold)(defaultState,tr=>defaultState=defaultState.apply(tr));
  assert.equal(pmToRich(defaultState.doc).doc.blocks[0].runs.length,3);
  assert.ok(toggleRichMark(state,tr=>state=state.apply(tr),schema.marks.bold));
  assert.deepEqual(pmToRich(state.doc).doc.blocks[0].runs,[{text:' x ',marks:[{type:'bold'}]}]);
  assert.deepEqual(richMarkState(state,schema.marks.bold),{active:true,mixed:false,enabled:true});
});

test('mixed range applies to all, whitespace-only range toggles, not code-block',()=>{
  const value={blocks:[{type:'paragraph',runs:[{text:'x',marks:[{type:'bold'}]},{text:' ',marks:[]}]},
    {type:'code_block',text:'literal'}]};
  let state=EditorState.create({schema,doc:schema.nodeFromJSON(richToPM(value))});
  const take=tr=>state=state.apply(tr);
  take(state.tr.setSelection(TextSelection.create(state.doc,1,3)));
  assert.equal(richMarkState(state,schema.marks.bold).mixed,true);
  toggleRichMark(state,take,schema.marks.bold);
  assert.deepEqual(pmToRich(state.doc).doc.blocks[0].runs,[{text:'x ',marks:[{type:'bold'}]}]);
  take(state.tr.setSelection(TextSelection.create(state.doc,2,3)));
  toggleRichMark(state,take,schema.marks.bold);
  assert.deepEqual(pmToRich(state.doc).doc.blocks[0].runs,[{text:'x',marks:[{type:'bold'}]},{text:' ',marks:[]}]);
  take(state.tr.setSelection(TextSelection.create(state.doc,5,6)));
  assert.equal(richMarkState(state,schema.marks.bold).enabled,false);
});

test('flat lists wrap multiple paragraphs, split one item, exit empty item without nesting',()=>{
  const {wrapInList,splitListItem,liftListItem}=require('prosemirror-schema-list');
  const input={blocks:[{type:'paragraph',runs:[{text:'one',marks:[]}]},{type:'paragraph',runs:[{text:'two',marks:[]}]}]};
  let state=EditorState.create({schema,doc:schema.nodeFromJSON(richToPM(input))});
  const dispatch=tr=>state=state.apply(tr);
  dispatch(state.tr.setSelection(TextSelection.create(state.doc,1,9)));
  assert.ok(wrapInList(schema.nodes.bullet_list)(state,dispatch));
  assert.equal(pmToRich(state.doc).doc.blocks[0].items.length,2);
  dispatch(state.tr.setSelection(TextSelection.atEnd(state.doc)));
  assert.ok(splitListItem(schema.nodes.list_item)(state,dispatch));
  assert.equal(pmToRich(state.doc).doc.blocks[0].items.length,3);
  assert.ok(liftListItem(schema.nodes.list_item)(state,dispatch));
  assert.deepEqual(pmToRich(state.doc).doc.blocks.map(b=>b.type),['bullet_list','paragraph']);
});

test('native Select All opens exact link label in one paragraph; multi-block label is unsupported',()=>{
  let state=EditorState.create({schema,doc:schema.nodeFromJSON(richToPM({blocks:[{type:'paragraph',runs:[{text:'Docs link',marks:[]}]}]}))});
  state=state.apply(state.tr.setSelection(new AllSelection(state.doc)));
  const link=selectionLink(state);
  assert.equal(link.text,'Docs link');
  assert.deepEqual([link.start,link.end],[1,10]);
  state=EditorState.create({schema,doc:schema.nodeFromJSON(richToPM({blocks:[{type:'paragraph',runs:[{text:'First',marks:[]}]},{type:'paragraph',runs:[{text:'Second',marks:[]}]}]}))});
  state=state.apply(state.tr.setSelection(new AllSelection(state.doc)));
  assert.equal(selectionLink(state),null);
});
