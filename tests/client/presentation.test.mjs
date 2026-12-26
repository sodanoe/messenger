import {test} from 'node:test';
import assert from 'node:assert/strict';
import {setup} from './support.mjs';

test('Размер окна ограничен, добавление предыдущей страницы сохраняет якорь среди 10 000 строк', async () => {
  const env = await setup();
  const { layoutRows, anchorAt, windowFor } = await env.load('components/ChatWindow/MessageList/historyLayout.js');
  const rows = Array.from({length:10000}, (_,i) => ({ message:{ id:i+1 }, day:i%40===0 ? 'day' : null, showSender:i%3===0 }));
  const heights = new Map(rows.map(({message:{id},showSender}) => [id, {size:48 + id % 120, groupStart:showSender}]));
  const first = layoutRows(rows.slice(50), heights, true);
  const anchor = anchorAt(first, 41347);
  const next = layoutRows(rows, heights, false);
  const view = windowFor(next, anchor, 750);
  const after = anchorAt(next, view.top);
  assert.equal(after.id, anchor.id);
  assert.equal(after.delta, anchor.delta);
  assert.ok(view.end - view.first < 60 && view.before > 0 && view.after > 0);
  assert.equal(windowFor(next, null, 750).end, 10000);
});

test('Повторный выбор диалога перемещает список без сброса истории', async () => {
  const { get, direct } = await setup();
  get().setCurrentChat(direct);
  get().addMessage({ id: 123, content: 'тест' });
  const { chatVersion, tailRequest } = get();
  get().setCurrentChat(direct);
  assert.equal(get().chatVersion, chatVersion);
  assert.equal(get().tailRequest, tailRequest + 1);
  assert.equal(get().messages[0].id, 123);
});

test('Язык сохраняется и не меняет имя собеседника при подстановке', async () => {
  const { load, storage } = await setup();
  const { tr, languageKey, setLanguage } = await load('i18n.js');
  assert.equal(tr('Чаты'), 'Чаты');
  setLanguage('en');
  assert.equal(storage.get(languageKey), 'en');
  assert.equal(tr('Чаты'), 'Chats');
  assert.equal(tr('Заблокировать {}?', 'Чаты'), 'Block Чаты?');
  setLanguage('unsupported');
  assert.equal(tr('Чаты'), 'Чаты');
});

test('Устаревший выбор оформления удаляется без потери цветовой темы и сессии', async () => {
  const env = await setup();
  const {clearRetiredLayoutPreference} = await env.load('utils/interfacePreferences.js');
  env.storage.set('theme','dark');
  env.storage.set('messenger:interface-style','classic');
  const token=env.storage.get('msng_token');
  clearRetiredLayoutPreference();
  assert.equal(env.storage.get('messenger:interface-style'),undefined);
  assert.equal(env.storage.get('theme'),'dark');
  assert.equal(env.storage.get('msng_token'),token);
});

test('Рабочая серия начинается после смены автора, паузы больше 5 минут или полуночи', async () => {
  const env = await setup();
  const { startsSenderGroup } = await env.load('utils/chatPresentation.js');
  const message = (sender_id, date) => ({ sender_id, created_at: date.toISOString() });
  const start = new Date(2026, 11, 25, 12, 0, 0);
  const a = message(10, start);
  assert.equal(startsSenderGroup(null, a), true);
  assert.equal(startsSenderGroup(a, message(10, new Date(+start + 300000))), false);
  assert.equal(startsSenderGroup(a, message(10, new Date(+start + 300001))), true);
  assert.equal(startsSenderGroup(a, message(11, new Date(+start + 1000))), true);
  assert.equal(startsSenderGroup(message(10, new Date(2026, 11, 25, 23, 59, 0)), message(10, new Date(2026, 11, 26, 0, 1, 0))), true);
});

test('Измерение начала серии не применяется к сообщению, ставшему продолжением', async () => {
  const env = await setup();
  const { layoutRows } = await env.load('components/ChatWindow/MessageList/historyLayout.js');
  const measured = new Map([[1, {size:73,groupStart:true}]]);
  assert.equal(layoutRows([{message:{id:1},showSender:true}], measured, false, 40).offset[1], 12+73);
  assert.equal(layoutRows([{message:{id:1},showSender:false}], measured, false, 40).offset[1], 12+40);
});

test('day boundaries and recipient-specific mentions preserve the sender band semantics',async()=>{
  const {load}=await setup();
  const {differentMessageDay,messageMentionsViewer}=await load('utils/chatPresentation.js');
  const first={sender_id:20,created_at:new Date(2026,11,25,23,59).toISOString()};
  const second={sender_id:20,created_at:new Date(2026,11,26,0,1).toISOString()};
  assert.equal(differentMessageDay(first,second),true);
  assert.equal(differentMessageDay(second,{...second,created_at:new Date(2026,11,26,18,0).toISOString()}),false);
  assert.equal(messageMentionsViewer({...first,mentions:[{user_id:10}]},10),true);
  assert.equal(messageMentionsViewer({...first,mentions:[{user_id:11}]},10),false);
  assert.equal(messageMentionsViewer({...first,group_mention:'here'},10),false);
  assert.equal(messageMentionsViewer({...first,group_mentioned:true},10),true);
  assert.equal(messageMentionsViewer({...first,group_mentioned:true},20),false);
});
