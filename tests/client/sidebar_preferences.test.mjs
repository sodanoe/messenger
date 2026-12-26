import { test } from 'node:test';
import assert from 'node:assert/strict';
import { readCollapsedSections, toggleCollapsedSection, writeCollapsedSections, sectionUnreadCount } from '../../frontend/src/utils/sidebarPreferences.js';
import { summarizeMentions, summarizeThreads, badgeText } from '../../frontend/src/utils/sidebarBadges.js';

test('collapsed sections are account scoped, validated, local, and recover from bad storage',()=>{
  const map=new Map();const storage={getItem:k=>map.get(k),setItem:(k,v)=>map.set(k,v)};
  const closed=toggleCollapsedSection({},'channels');writeCollapsedSections(12,closed,storage);
  assert.deepEqual(readCollapsedSections(12,storage),{channels:true});
  assert.deepEqual(readCollapsedSections(13,storage),{});
  assert.deepEqual(toggleCollapsedSection(closed,'channels'),{});
  assert.equal(toggleCollapsedSection(closed,'__proto__'),closed);
  map.set('messenger:sidebar-collapsed:12',JSON.stringify({channels:true,groups:1,arbitrary:true}));
  assert.deepEqual(readCollapsedSections(12,storage),{channels:true});
  map.set('messenger:sidebar-collapsed:12','malformed');assert.deepEqual(readCollapsedSections(12,storage),{});
  assert.equal(sectionUnreadCount([{has_unread:true},{has_unread:false},{has_unread:true}]),2);
});
test('badge counts distinguish real known items, page lower bounds and 3-digit overflow',()=>{
  const mentions=summarizeMentions({mentions:[{chat_id:5,read:false},{chat_id:5,read:true},{chat_id:8,read:false}],next_cursor:12});
  assert.deepEqual(mentions,{count:2,partial:true,byChat:{5:1,8:1}});
  assert.deepEqual(summarizeThreads({threads:[{unread_count:101},{unread_count:70}], next_cursor:null}),{count:171,partial:false});
  assert.equal(badgeText(171),'171');assert.equal(badgeText(250,true),'250+');assert.equal(badgeText(1120),'999+');
  assert.equal(badgeText(0,true),'…');assert.equal(badgeText(0,false),'');
});
