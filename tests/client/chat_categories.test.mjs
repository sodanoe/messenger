import {test} from 'node:test';
import assert from 'node:assert/strict';
import {setup} from './support.mjs';
import {readSidebarWidth,writeSidebarWidth,sidebarWidthBounds,normalizeSidebarWidth,readCollapsedSections,toggleCollapsedSection,writeCollapsedSections} from '../../frontend/src/utils/sidebarPreferences.js';

const plain=value=>JSON.parse(JSON.stringify(value));
const snapshot={revision:'test-revision',categories:[{id:10,name:'Work',position:0},{id:11,name:'Personal',position:1}],assignments:[{chat_id:1,category_id:10},{chat_id:2,category_id:10},{chat_id:3,category_id:11},{chat_id:4,category_id:11},{chat_id:5,category_id:10}]};

test('category projection preserves single visibility, favorite/archive priority, recency and filters',async()=>{
  const {load}=await setup();
  const {partitionCategories,validateCategories,categoryOrder}=await load('utils/chatCategories.js');
  const chats=[
    {id:5,type:'direct',has_unread:true},
    {id:1,type:'group',channel:{slug:'work'}},
    {id:2,type:'direct',favorite:true,has_unread:true},
    {id:3,type:'group',archived:true},
    {id:4,type:'direct',hidden:true,has_unread:true},
    {id:6,type:'direct'},
  ];
  const validated=validateCategories(snapshot);
  const a=partitionCategories(chats,'all',validated);
  assert.deepEqual(plain(a.categories.map(category=>category.chats.map(chat=>chat.id))),[[5,1],[]]);
  assert.deepEqual(plain(a.favorites.map(chat=>chat.id)),[2]);
  assert.deepEqual(plain(a.archived.map(chat=>chat.id)),[3]);
  assert.deepEqual(plain(a.active.map(chat=>chat.id)),[6]);
  const unread=partitionCategories(chats,'unread',validated);
  assert.deepEqual(plain(unread.categories.map(category=>category.chats.map(chat=>chat.id))),[[5],[]]);
  assert.deepEqual(plain(categoryOrder(validated.categories,11,-1)),[11,10]);
  assert.equal(categoryOrder(validated.categories,10,-1),null);
  const deleted=partitionCategories(chats,'all',{...validated,categories:[],assignments:[]});
  assert.deepEqual(plain(deleted.active.map(chat=>chat.id)),[5,1,6]);
});
test('category response validation rejects duplicate, dangling or malformed layout',async()=>{
  const {load}=await setup();
  const {validateCategories}=await load('utils/chatCategories.js');
  assert.throws(()=>validateCategories({...snapshot,assignments:[{chat_id:1,category_id:999}]}));
  assert.throws(()=>validateCategories({...snapshot,assignments:[...snapshot.assignments,snapshot.assignments[0]]}));
  assert.throws(()=>validateCategories({...snapshot,categories:[snapshot.categories[0],snapshot.categories[0]]}));
});
test('category API submits scoped revisions and whole ordered snapshot',async()=>{
  const env=await setup(()=>Response.json(snapshot));
  const {fetchChatCategories,mutateChatCategories}=await env.load('services/chatCategories.js');
  assert.deepEqual(plain(await fetchChatCategories()),snapshot);
  await mutateChatCategories({type:'create',name:'New'},snapshot.revision);
  await mutateChatCategories({type:'rename',id:10,name:'Renamed'},snapshot.revision);
  await mutateChatCategories({type:'order',ids:[11,10]},snapshot.revision);
  await mutateChatCategories({type:'assign',chatId:3,categoryId:11},snapshot.revision);
  await mutateChatCategories({type:'assign',chatId:3,categoryId:null},snapshot.revision);
  await mutateChatCategories({type:'delete',id:10},snapshot.revision);
  assert.deepEqual(env.calls.map(call=>[call.url,call.opts.method]),[
    ['/chat-categories/','GET'],['/chat-categories/','POST'],['/chat-categories/10','PATCH'],
    ['/chat-categories/order','PUT'],['/chat-categories/assignments/3','PUT'],['/chat-categories/assignments/3','PUT'],['/chat-categories/10','DELETE']
  ]);
  assert.deepEqual(JSON.parse(env.calls[3].opts.body),{expected_revision:snapshot.revision,category_ids:[11,10]});
  assert.deepEqual(JSON.parse(env.calls[5].opts.body),{expected_revision:snapshot.revision,category_id:null});
  assert.ok(env.calls.slice(1).every(call=>JSON.parse(call.opts.body).expected_revision===snapshot.revision));
});
test('sidebar desired width and custom collapse stay device/account local, bounded and validated',()=>{
  const map=new Map(),storage={getItem:k=>map.get(k),setItem:(k,v)=>map.set(k,v)};
  writeSidebarWidth(1,475,storage);
  assert.equal(readSidebarWidth(1,storage),475);
  assert.equal(readSidebarWidth(2,storage),320);
  assert.deepEqual(sidebarWidthBounds(1024),{min:280,max:480});
  assert.deepEqual(sidebarWidthBounds(1024,320),{min:280,max:284});
  assert.deepEqual(sidebarWidthBounds(768,320),{min:280,max:280});
  assert.equal(readSidebarWidth(1,storage),475); // clamp never changes desired storage
  assert.equal(normalizeSidebarWidth(Infinity),320);
  writeCollapsedSections(1,toggleCollapsedSection({},'cat:10'),storage);
  assert.deepEqual(readCollapsedSections(1,storage),{'cat:10':true});
  assert.deepEqual(readCollapsedSections(2,storage),{});
  assert.deepEqual(toggleCollapsedSection({},'cat:0'),{});
  const bad={getItem(){throw Error()},setItem(){throw Error()}};
  assert.equal(readSidebarWidth(1,bad),320);
  assert.doesNotThrow(()=>writeSidebarWidth(1,400,bad));
});

test('sidebar double-click reset writes only when resizing is enabled',async()=>{
  for(const [description,windowWidth,account,rightOpen,expectedEnabled] of [
    ['mobile',360,1,false,false],
    ['no room with right panel',768,1,true,false],
    ['guest',1280,null,false,false],
    ['desktop',1280,1,false,true],
  ]){
    const changes=[];
    const env=await setup(undefined,{
      windowWidth,
      reactApi:{useState(initial){return [typeof initial==='function'?initial():initial,value=>changes.push(value)];}},
    });
    writeSidebarWidth(1,475,{setItem:(key,value)=>env.storage.set(key,value)});
    const {useSidebarWidth}=await env.load('hooks/useSidebarWidth.js');
    const width=useSidebarWidth({current:null},account,1,rightOpen);
    assert.equal(width.enabled,expectedEnabled,description);
    width.props.onDoubleClick();
    assert.equal(env.storage.get('messenger:sidebar-width:1'),expectedEnabled?'320':'475',description);
    assert.equal(changes.length,expectedEnabled?1:0,description);
    assert.equal(env.storage.has('messenger:sidebar-width:null'),false,description);
  }
});
