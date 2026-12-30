import { canonicalizeRich,richRenderable } from './richContent.js';
const overlayExcluded=marks=>marks.some(mark=>mark.type==='link'||mark.type==='code');
const matchToken=(occurrence,text)=>{
  if(typeof occurrence.username!=='string')return false;
  if(occurrence.kind==='group')return ['here','channel'].includes(occurrence.group)&&occurrence.username===occurrence.group&&text==='@'+occurrence.group;
  if(occurrence.kind!=='user'||!Number.isSafeInteger(occurrence.user_id)||occurrence.user_id<=0)return false;
  return text==='@'+occurrence.username||text==='@{'+occurrence.username+'}';
};
function positions(text) {
  const chars=Array.from(text),utf16=[0];let offset=0;
  for(const char of chars){offset+=char.length;utf16.push(offset);}
  const scalar=new Map(utf16.map((point,index)=>[point,index]));
  return {chars,scalar};
}
function ranges(text,pattern,scalar){
  if(!pattern)return [];
  return Array.from(text.matchAll(pattern),match=>({start:scalar.get(match.index),end:scalar.get(match.index+match[0].length),text:match[0]}))
    .filter(range=>range.start!==undefined&&range.end!==undefined&&range.end>range.start);
}
function regexFor(query){
  if(typeof query!=='string'||!query)return null;
  try{return new RegExp(query.replace(/[.*+?^${}()|[\]\\]/g,'\\$&'),'giu');}catch{return null;}
}
function overlapsSorted(ranges,range){
  // Nonoverlapping sorted ranges: first range ending after requested start.
  let lo=0,hi=ranges.length;
  while(lo<hi){const mid=(lo+hi)>>1;if(ranges[mid].end<=range.start)lo=mid+1;else hi=mid;}
  return lo<ranges.length&&ranges[lo].start<range.end;
}
function mapOccurrences(occurrences){
  const map=new Map();
  if(!Array.isArray(occurrences))return map;
  // Absolute projection length bounds the maximum number of real occurrences.
  for(const value of occurrences.slice(0,256)){
    if(!value||!Number.isSafeInteger(value.block)||value.block<0||
       !(value.item===null||Number.isSafeInteger(value.item)&&value.item>=0)||
       !Number.isSafeInteger(value.start)||!Number.isSafeInteger(value.end)||value.start<0||value.end<=value.start)continue;
    const key=value.block+':'+value.item;
    const list=map.get(key)||[];list.push(value);map.set(key,list);
  }
  return map;
}
function emojiRegistry(customEmojis){
  const map=new Map();
  if(!Array.isArray(customEmojis))return map;
  for(const entry of customEmojis){
    if(typeof entry?.shortcode==='string'&&/^[a-zA-Z0-9_]+$/.test(entry.shortcode)&&
      typeof entry.url==='string'&&/^\/media\/emojis\/[A-Za-z0-9._-]+$/.test(entry.url))map.set(':'+entry.shortcode+':',entry.url);
  }
  return map;
}
function segmentRuns(runs,occurrences,query,customEmojis) {
  const text=runs.map(run=>run.text).join('');
  const {chars,scalar}=positions(text);
  let offset=0;
  const indexed=runs.map(run=>{
    const start=offset;offset+=Array.from(run.text).length;
    return {start,end:offset,marks:run.marks};
  });
  const excluded=indexed.filter(run=>overlayExcluded(run.marks));
  // These are server-authorized occurrence coordinates, not guessed mentions.
  // Validate context and expected text again; absent/malformed => literal.
  const sorted=(occurrences||[]).filter(occurrence=>occurrence.end<=chars.length&&
    matchToken(occurrence,chars.slice(occurrence.start,occurrence.end).join(''))&&
    !overlapsSorted(excluded,occurrence)).sort((a,b)=>a.start-b.start||a.end-b.end);
  const mentions=[];
  for(const occurrence of sorted){
    if(!mentions.length||mentions.at(-1).end<=occurrence.start)mentions.push(occurrence);
  }
  const highlights=ranges(text,regexFor(query),scalar);
  const emojiRanges=ranges(text,/:([a-zA-Z0-9_]+):/gu,scalar).filter(range=>
    customEmojis.has(range.text)&&!overlapsSorted(excluded,range)&&!overlapsSorted(mentions,range));
  const boundaries=new Set([0,chars.length]);
  for(const range of [...indexed,...mentions,...highlights,...emojiRanges]){boundaries.add(range.start);boundaries.add(range.end);}
  const cuts=[...boundaries].sort((a,b)=>a-b);
  const result=[];
  let ri=0,mi=0,hi=0,ei=0;
  for(let i=0;i<cuts.length-1;i++){
    const start=cuts[i],end=cuts[i+1];
    if(start===end)continue;
    while(indexed[ri]?.end<=start)ri++;
    while(mentions[mi]?.end<=start)mi++;
    while(highlights[hi]?.end<=start)hi++;
    while(emojiRanges[ei]?.end<=start)ei++;
    const run=indexed[ri],mention=mentions[mi]?.start<=start?mentions[mi]:null;
    const highlight=highlights[hi]?.start<=start;
    const emoji=emojiRanges[ei]?.start<=start?emojiRanges[ei]:null;
    if(emoji){
      if(start===emoji.start)result.push({text:emoji.text,marks:run.marks,emojiUrl:customEmojis.get(emoji.text),highlight:Boolean(highlight)});
      continue; // One image, even across run boundaries.
    }
    result.push({text:chars.slice(start,end).join(''),marks:run.marks,
      ...(mention?{mention:mention.username}:{}),highlight:Boolean(highlight)});
  }
  return result;
}
function planCanonical(doc,{occurrences,query,customEmojis}={}){
  const mapped=mapOccurrences(occurrences);
  const registry=emojiRegistry(customEmojis);
  return doc.blocks.map((block,bi)=>{
    if(['code_block','image'].includes(block.type))return block;
    if(block.type==='paragraph')return {type:block.type,segments:segmentRuns(block.runs,mapped.get(bi+':null'),query,registry)};
    return {type:block.type,...(block.type==='ordered_list'?{start:block.start}:{}),items:block.items.map((item,ii)=>
      segmentRuns(item.runs,mapped.get(bi+':'+ii),query,registry))};
  });
}

export function richRenderPlan(input,options){
  return planCanonical(canonicalizeRich(input).doc,options);
}
export function richMessageRenderPlan(message,options){
  const doc=richRenderable(message);
  return doc?planCanonical(doc,{...options,occurrences:message.rich_mentions}):null;
}
