import { test } from 'node:test';
import assert from 'node:assert/strict';
import { visibleHistoryAnchor,historyAnchorTarget,boundedScrollTop,historyWasClamped } from '../../frontend/src/utils/visibleHistoryAnchor.js';
import { layoutRows,windowFor } from '../../frontend/src/components/ChatWindow/MessageList/historyLayout.js';

test('capture the real visible message, including signed offset before a row',()=>{
  let nodes=[
    {dataset:{msgId:'10'},getBoundingClientRect:()=>({top:-50,bottom:9})},
    {dataset:{msgId:'11'},getBoundingClientRect:()=>({top:32,bottom:88})},
    {dataset:{msgId:'12'},getBoundingClientRect:()=>({top:88,bottom:190})},
  ];
  const box={clientHeight:100,clientTop:2,scrollTop:1000,scrollHeight:3000,
    getBoundingClientRect:()=>({top:10}),querySelectorAll:()=>nodes,
    querySelector:()=>nodes[1]};
  const anchor=visibleHistoryAnchor(box,'[data-msg-id]','msgId');
  assert.deepEqual(anchor,{id:11,delta:-20,fallback:1000,kind:'dom'});
  // A photo above the anchor grows; restore the same actual message and
  // signed viewport offset, not a row inferred from old estimated offsets.
  nodes[1]={...nodes[1],getBoundingClientRect:()=>({top:452,bottom:508})};
  assert.equal(historyAnchorTarget(box,()=>'',anchor),1420);
  assert.equal(historyAnchorTarget(box,()=>'',{...anchor,delta:200}),1495);
  assert.equal(boundedScrollTop(box,4000),2900);
  assert.equal(boundedScrollTop(box,-5),0);
  nodes=[];
  assert.equal(visibleHistoryAnchor(box,'[data-msg-id]','msgId'),null);
});

test('virtual slice keeps an actual anchor mounted inside an unmeasured tall row',()=>{
  const rows=Array.from({length:1000},(_,i)=>({message:{id:i+1},showSender:false}));
  const layout=layoutRows(rows,new Map(),true);
  const anchor={id:500,delta:6000,fallback:1000,kind:'dom'};
  const view=windowFor(layout,anchor,640);
  assert.ok(view.first<=499&&view.end>499);
  assert.ok(view.end-view.first<=100);
  // Model accounts for the exact CSS 40px bottom padding.
  assert.equal(layout.total,layout.offset.at(-1)+40);
});

test('unmeasured private photos reserve the same nominal placeholder in the virtual model',()=>{
  const rows=[{message:{id:1,media_url:'/media/a.webp'},showSender:false},
    {message:{id:2},showSender:false}];
  const layout=layoutRows(rows,new Map(),false);
  assert.equal(layout.offset[1]-layout.offset[0],200);
  assert.equal(layout.offset[2]-layout.offset[1],40);
});

test('a browser clamp after shrinking content is not user arrival at the tail',()=>{
  const box={scrollTop:2484,scrollHeight:3000,clientHeight:516};
  assert.equal(historyWasClamped(box,2488),true);
  assert.equal(historyWasClamped(box,2300),false);
  assert.equal(historyWasClamped(box,null),false);
  box.scrollTop=2300;
  assert.equal(historyWasClamped(box,2488),false);
});
