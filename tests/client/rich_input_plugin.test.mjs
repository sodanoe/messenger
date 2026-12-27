import {test} from 'node:test';
import assert from 'node:assert/strict';
import {setTimeout as tick} from 'node:timers/promises';
// Use the very same ESM PM instances as the plugin (not a second CJS history).
import {Schema} from '../../frontend/node_modules/prosemirror-model/dist/index.js';
import {EditorState,TextSelection} from '../../frontend/node_modules/prosemirror-state/dist/index.js';
import {history,undo,redo} from '../../frontend/node_modules/prosemirror-history/dist/index.js';
import {createRichSchema} from '../../frontend/src/utils/richPMSchema.js';
import {richInputPlugin} from '../../frontend/src/utils/richInputPlugin.js';
import {richToPM,pmToRich} from '../../frontend/src/utils/richProseMirror.js';
import {blankRich,richDraft,RICH_LIMITS} from '../../frontend/src/utils/richContent.js';
import {pendingRichDraft} from '../../frontend/src/utils/composerInput.js';
import {toggleRichMark} from '../../frontend/src/utils/richPMCommands.js';

const schema = createRichSchema(Schema);
const run = (text,...marks) => ({text,marks:marks.map(mark => typeof mark === 'string' ? {type:mark} : mark)});
const paragraph = (...runs) => ({type:'paragraph',runs});

test('only a pristine rich paragraph can relinquish the composer to a legacy fallback',()=>{
  assert.equal(pendingRichDraft(richDraft(blankRich())),null);
  assert.equal(pendingRichDraft({...richDraft(blankRich()),active:false}),null);
  for (const draft of [richDraft({blocks:[paragraph(run(' '))]}),richDraft({blocks:[paragraph(),paragraph()]}),
    richDraft({blocks:[{type:'code_block',text:''}]}),richDraft({blocks:[{type:'bullet_list',items:[{runs:[]}]}]}),
    {format:'unavailable-rich-draft',content:''},{...richDraft({blocks:[paragraph(run('**literal**'))]}),active:false}]) {
    assert.equal(pendingRichDraft(draft),draft);
  }
});

// Real PM transactions and history at the view props boundary. No DOM/React.
function editor(input = blankRich()) {
  const plugin = richInputPlugin(), doc = schema.nodeFromJSON(richToPM(input));
  const state = EditorState.create({schema,doc,selection:TextSelection.atEnd(doc),plugins:[history(),plugin]});
  const view = {state,editable:true,composing:false,hasFocus:()=>true,changes:0,
    dispatch:tr => {
      view.state = view.state.apply(tr);
      if (tr.docChanged) view.changes++;
    },
    input(text,from=view.state.selection.from,to=view.state.selection.to) {
      const deflt = () => view.state.tr.insertText(text,from,to);
      if (!plugin.props.handleTextInput(view,from,to,text,deflt)) view.dispatch(deflt());
    },
    type(text) { for (const char of text) view.input(char); },
    insert(text) { view.dispatch(view.state.tr.insertText(text)); },
    select(from,to=from) { view.dispatch(view.state.tr.setSelection(TextSelection.create(view.state.doc,from,to))); },
    key(key,extra={}) { return plugin.props.handleKeyDown(view,{key,...extra}); },
    dom(name,data,extra={}) { return plugin.props.handleDOMEvents[name](view,{data,...extra}); },
    blocks() { view.state.doc.check(); return pmToRich(view.state.doc).doc.blocks; },
  };
  return view;
}

test('completed suffix only; preserve whitespace, emoji, mentions and nested marks',()=>{
  const v = editor();
  v.type('😀 ** bold _курсив_ ~~@user_name~~ ** done');
  assert.deepEqual(v.blocks(),[paragraph(run('😀 '),run(' bold ','bold'),run('курсив','bold','italic'),
    run(' ','bold'),run('@user_name','bold','strike'),run(' ','bold'),run(' done'))]);
  v.type(' __x__ *y* ~~z~~ `**literal** @here`!');
  assert.deepEqual(v.blocks()[0].runs.slice(-8),[run('x','bold'),run(' '),run('y','italic'),run(' '),
    run('z','strike'),run(' '),run('**literal** @here','code'),run('!')]);
});

test('closing a typed style does not close toolbar styles or flatten marked islands',()=>{
  const v = editor();
  toggleRichMark(v.state,v.dispatch,schema.marks.italic);
  v.type('**bold **more');
  assert.deepEqual(v.blocks(),[paragraph(run('bold ','bold','italic'),run('more','italic'))]);
  const nested = editor();
  nested.type('**`_code_` [link](https://a.org)**.');
  assert.deepEqual(nested.blocks(),[paragraph(run('_code_','bold','code'),run(' ','bold'),
    run('link','bold',{type:'link',href:'https://a.org'}),run('.'))]);
});

test('unmatched/escaped syntax, identifiers, URL paths and unsupported constructs stay literal',()=>{
  for (const source of ['**open*','***ambiguous***','\\**literal**','**literal\\**','\\_lit_',
    '\\`x`','\\[label](https://a.org)','\\- ','a_b_c','@_name_','@channel @here','2 * 3 *',
    'https://a.org/_user_','https://a.org/(_user_)','@{_user_}','**   **','foo**bar**','**a\nb**','x'.repeat(4096)+' **y**']) {
    const v = editor(); v.type(source);
    assert.deepEqual(v.blocks(),[paragraph(run(source))],source);
  }
});

test('only explicit safe links; retain original href, title and styled label',()=>{
  for (const href of ['HTTP://Example.org/a_(b)?v=2','https://a.org','mailto:a@b.org']) {
    const v = editor(); v.type(`[**docs**](${href} "title")!`);
    assert.deepEqual(v.blocks(),[paragraph(run('docs','bold',{type:'link',href,title:'title'}),run('!'))]);
  }
  for (const source of ['![img](https://a.org)','[x](javascript:alert(1))','[x](data:text/html,test)',
    '[x](//a.org)','[x](https://u:p@a.org)','[x](mailto:a@b.org%0Abcc:a)','[x](https://a.org/\\x)',
    '[x](https://a.org/\u202e)','[x](https://a.org/"onclick")','[ ](https://a.org)',
    '[x](https://a.org "'+ 't'.repeat(257)+'")','[x](file:///tmp/x)','[x] y](https://a.org)','<img src=x onerror=alert(1)>']) {
    const v = editor(); v.type(source);
    assert.deepEqual(v.blocks(),[paragraph(run(source))],source);
  }
  const v = editor(); v.type('[`code`](https://a.org)');
  assert.deepEqual(v.blocks(),[paragraph(run('['),run('code','code'),run('](https://a.org)'))]);
});

test('only whole top-level lines become flat lists or fences; Shift+Enter keeps previous marks',()=>{
  for (const prefix of ['- ','* ','+ ','1. ','42) ']) {
    const v = editor(); v.type(prefix+'- **x**');
    const list = /^\d/.test(prefix) ? {type:'ordered_list',start:parseInt(prefix,10)} : {type:'bullet_list'};
    assert.deepEqual(v.blocks(),[{...list,items:[{runs:[run('- '),run('x','bold')]}]}]);
  }
  const v = editor(); v.type('_before_'); v.insert('\n'); v.type('```JS **literal**');
  assert.deepEqual(v.blocks(),[paragraph(run('before','italic')),{type:'code_block',language:'js',text:'**literal**'}]);
  for (const source of ['0. ','1000000000. ','```a.b ','prefix - ','```` ']) {
    const v = editor(); v.type(source); assert.deepEqual(v.blocks(),[paragraph(run(source))]);
  }
});

test('conversion has a separate undo step and publishes no intermediate literal draft',()=>{
  for (const source of ['**bold **','`x`','- ','9. ','``` ','[x](https://a.org)']) {
    const v = editor(); v.type(source);
    assert.equal(v.changes,source.length);
    const result = v.blocks();
    assert.notDeepEqual(result,[paragraph(run(source))]);
    assert.ok(undo(v.state,v.dispatch));
    assert.deepEqual(v.blocks(),[paragraph(run(source))]);
    assert.equal(v.state.selection.from,source.length+1);
    assert.ok(redo(v.state,v.dispatch)); assert.deepEqual(v.blocks(),result);
    v.type('!');
    if (result[0].type === 'paragraph') assert.deepEqual(v.blocks()[0].runs.at(-1),run('!'));
    assert.ok(undo(v.state,v.dispatch)); assert.deepEqual(v.blocks(),result);
  }
});

test('immediate Backspace restores literal; Esc, IME, modified keys, movement and later typing do not',()=>{
  const v = editor(); v.type('**x**');
  assert.equal(v.key('Escape'),false);
  for (const flags of [{ctrlKey:true},{isComposing:true},{keyCode:229},{defaultPrevented:true}]) {
    assert.equal(v.key('Backspace',flags),false);
  }
  assert.ok(v.key('Backspace')); assert.deepEqual(v.blocks(),[paragraph(run('**x**'))]);
  assert.equal(v.key('Backspace'),false);
  v.type(' _new_'); v.select(1); assert.equal(v.key('Backspace'),false);
  const w = editor(); w.type('_x_!'); assert.equal(w.key('Backspace'),false);
  assert.ok(undo(w.state,w.dispatch)); w.type('?');
  assert.deepEqual(w.blocks(),[paragraph(run('x','italic'),run('?'))]);
});

test('virtual keyboard deletion reverts only a cancellable non-composing backward delete',()=>{
  const v = editor(); v.type('2. ');
  let prevented = 0;
  const event = {inputType:'deleteContentBackward',cancelable:true,preventDefault:()=>prevented++};
  for (const flags of [{cancelable:false},{isComposing:true},{inputType:'historyUndo'}]) {
    assert.equal(v.dom('beforeinput',null,{...event,...flags}),false);
  }
  assert.ok(v.dom('beforeinput',null,event));
  assert.equal(prevented,1);
  assert.deepEqual(v.blocks(),[paragraph(run('2. '))]);
});

test('loaded drafts, paste, bulk replacement, protected marks and selection changes never seed shortcuts',()=>{
  const v = editor({blocks:[paragraph(run('**draft*'))]}); v.type('*');
  v.insert(' **paste** _paste'); v.type('_'); v.input(' **bulk**');
  assert.deepEqual(v.blocks(),[paragraph(run('**draft** **paste** _paste_ **bulk**'))]);
  const w = editor(); w.type('**abc*'); w.select(1); w.select(7); w.type('*');
  assert.deepEqual(w.blocks(),[paragraph(run('**abc**'))]);
  const x = editor(); x.type('**abc*x'); x.select(7,8); x.input('*');
  assert.deepEqual(x.blocks(),[paragraph(run('**abc**'))]);
  const code = editor(); toggleRichMark(code.state,code.dispatch,schema.marks.code); code.type('**x**');
  assert.deepEqual(code.blocks(),[paragraph(run('**x**','code'))]);
});

test('IME defers until committed; stale, cancelled, blurred and superseded sessions cannot format',async()=>{
  for (const action of ['commit','edit','cancel','blur','restart','destroy','disabled']) {
    const v = editor(); v.type('**'); v.dom('compositionstart'); v.composing = true;
    v.input('漢'); v.input('漢字**',3,4);
    assert.deepEqual(v.blocks(),[paragraph(run('**漢字**'))]);
    v.dom('compositionend',action==='cancel' ? '' : '漢字**'); v.composing = false;
    if (action==='edit') v.type('!');
    if (action==='blur') v.dom('blur');
    if (action==='restart') { v.dom('compositionstart'); v.dom('compositionend','**'); }
    if (action==='destroy') v.isDestroyed = true;
    if (action==='disabled') v.editable = false;
    await tick(5);
    assert.deepEqual(v.blocks(),[paragraph(action==='commit' ? run('漢字','bold') : run('**漢字**'+(action==='edit'?'!':'')))],action);
  }
});

test('link budget failure keeps the last typed character instead of dropping the input',()=>{
  const links = Array.from({length:RICH_LIMITS.link_runs_raw},(_,i)=>run('a',{type:'link',href:`https://a.org/${i}`}));
  const v = editor({blocks:[paragraph(...links),paragraph()]}); v.type('[one](https://a.org)');
  assert.deepEqual(v.blocks().at(-1),paragraph(run('[one](https://a.org)')));
  assert.equal(v.key('Backspace'),false);
});
