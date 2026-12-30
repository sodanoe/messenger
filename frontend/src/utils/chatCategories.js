import {partitionConversations} from './chatListFilters';

const positiveId=value=>Number.isSafeInteger(value)&&value>0;
export function validateCategories(data){
  if(typeof data?.revision!=='string'||!data.revision||!Array.isArray(data.categories)||!Array.isArray(data.assignments)||data.categories.length>30)throw new TypeError('Invalid categories response');
  const ids=new Set();
  const categories=data.categories.map((cat,index)=>{
    if(!positiveId(cat?.id)||ids.has(cat.id)||typeof cat.name!=='string'||!cat.name.trim()||[...cat.name].length>40||cat.position!==index)throw new TypeError('Invalid category');
    ids.add(cat.id);
    return {id:cat.id,name:cat.name,position:cat.position};
  });
  const chats=new Set();
  const assignments=data.assignments.map(item=>{
    if(!positiveId(item?.chat_id)||chats.has(item.chat_id)||!ids.has(item.category_id))throw new TypeError('Invalid category assignment');
    chats.add(item.chat_id);
    return {chat_id:item.chat_id,category_id:item.category_id};
  });
  return {revision:data.revision,categories,assignments};
}
export function partitionCategories(chats,filter,snapshot){
  const {favorites,active,archived}=partitionConversations(chats,filter);
  const categories=(snapshot?.categories??[]).map(category=>({...category,chats:[]}));
  const byId=new Map(categories.map(item=>[item.id,item]));
  const assignments=new Map((snapshot?.assignments??[]).map(item=>[item.chat_id,item.category_id]));
  const regular=[];
  for(const chat of active){
    const category=byId.get(assignments.get(chat.id));
    if(category)category.chats.push(chat);
    else regular.push(chat);
  }
  return {favorites,active:regular,archived,categories,assignments};
}
export function categoryOrder(categories,id,step){
  const ids=categories.map(item=>item.id);
  const index=ids.indexOf(id), target=index+step;
  if(index<0||target<0||target>=ids.length||![1,-1].includes(step))return null;
  [ids[index],ids[target]]=[ids[target],ids[index]];
  return ids;
}
