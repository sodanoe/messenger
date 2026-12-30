import { eligibleRichMentionCount } from './richMentionLimit.js';

/** Canonical rich-v1 wire model. No editor dependency, HTML or Markdown parser. */
export const RICH_FORMAT = 'rich-v1';
export const RICH_LIMITS = Object.freeze({
  plain_codepoints:32768,canonical_utf8_bytes:196608,raw_http_bytes:524288,
  blocks:256,list_items_total:256,runs_total:1024,marks_per_run:5,link_runs_raw:128,
  href_codepoints:2048,title_codepoints:256,language_ascii:32,json_depth:16,mention_occurrences:256,
});
const markOrder=['bold','italic','strike','code','link'];
const fail=()=>{throw new TypeError('Invalid rich-v1 document');};
const object=value=>value!==null&&typeof value==='object'&&!Array.isArray(value);
const own=(value,key)=>Object.hasOwn(value,key);
function keys(value,required,optional=[]) {
  if(!object(value)||required.some(key=>!own(value,key))||
    Object.keys(value).some(key=>!required.includes(key)&&!optional.includes(key)))fail();
}
export const scalarLength=value=>Array.from(value).length;
export const scalarSlice=(value,start,end)=>Array.from(value).slice(start,end).join('');
function string(value,limit,body=false) {
  if(typeof value!=='string'||value.length>limit*2||scalarLength(value)>limit||/[\uD800-\uDFFF]/u.test(value))fail();
  // Cc: LF and tab are legitimate body text, but not link title/URL.
  if(/\p{Cc}/u.test(body?value.replace(/[\n\t]/g,''):value))fail();
  return value;
}
export function normalizePastedText(value){return value.replace(/\r\n?/g,'\n');}
// A-labels are explicit, not converted from user text. Decode the bounded
// RFC3492 form only to reject non-text labels (e.g. emoji); final IDNA context
// validation is server authoritative. No punycode/URL rewrite is returned.
function allowedALabel(label) {
  if(!label.toLowerCase().startsWith('xn--'))return true;
  const input=label.slice(4).toLowerCase(),delimiter=input.lastIndexOf('-');
  const output=delimiter<0?[]:Array.from(input.slice(0,delimiter),char=>char.codePointAt(0));
  let pos=delimiter<0?0:delimiter+1,n=128,i=0,bias=72;
  if(pos>=input.length)return false;
  function adapt(delta,count,first){
    delta=first?Math.floor(delta/700):Math.floor(delta/2);
    delta+=Math.floor(delta/count);
    let k=0;
    while(delta>455){delta=Math.floor(delta/35);k+=36;}
    return k+Math.floor(36*delta/(delta+38));
  }
  while(pos<input.length){
    const old=i;let weight=1;
    for(let k=36;;k+=36){
      if(pos>=input.length)return false;
      const code=input.charCodeAt(pos++);
      const digit=code>=97&&code<=122?code-97:code>=48&&code<=57?code-22:36;
      if(digit>=36||i+digit*weight>Number.MAX_SAFE_INTEGER)return false;
      i+=digit*weight;
      const t=k<=bias?1:k>=bias+26?26:k-bias;
      if(digit<t)break;
      weight*=36-t;if(!Number.isSafeInteger(weight))return false;
    }
    const size=output.length+1;
    bias=adapt(i-old,size,old===0);
    n+=Math.floor(i/size);i%=size;
    if(n>0x10ffff||n>=0xd800&&n<=0xdfff)return false;
    output.splice(i++,0,n);
  }
  return output.length>0&&/^[\p{Letter}\p{Mark}\p{Number}-]+$/u.test(String.fromCodePoint(...output));
}
export function safeRichHref(raw) {
  try {
    string(raw,RICH_LIMITS.href_codepoints);
    if(!raw||/[\p{White_Space}\uFEFF\\<>"\u061c\u200e\u200f\u202a-\u202e\u2066-\u2069]/u.test(raw))return null;
    if(/^https?:\/\//i.test(raw)) {
      // Validate the literal authority before WHATWG has an opportunity to
      // repair an ambiguous numeric hostname, empty port or Unicode host.
      const authority=/^https?:\/\/([^/?#]+)/i.exec(raw)?.[1];
      if(!authority)return null;
      const ipv6=authority.startsWith('[');
      const parts=ipv6?/^\[([0-9A-Fa-f:.]+)\](?::([0-9]+))?$/.exec(authority)
        :/^([A-Za-z0-9.-]+)(?::([0-9]+))?$/.exec(authority);
      if(!parts)return null;
      const [,host,port]=parts;
      if(port!==undefined&&(port.length>5||Number(port)<1||Number(port)>65535))return null;
      const url=new URL(raw);
      if(!['http:','https:'].includes(url.protocol)||!url.hostname||url.username||url.password)return null;
      if(ipv6){
        if(!host.includes(':')||!url.hostname.startsWith('['))return null;
      }else{
        const name=host.endsWith('.')?host.slice(0,-1):host;
        if(!name||name.length>253)return null;
        const labels=name.split('.');
        if(/^(?:[0-9]+|0[xX][0-9A-Fa-f]*)$/.test(labels.at(-1))){
          if(host.endsWith('.')||labels.length!==4||labels.some(label=>!/^(?:0|[1-9][0-9]{0,2})$/.test(label)||Number(label)>255))return null;
        }else if(labels.some(label=>!/^[A-Za-z0-9](?:[A-Za-z0-9-]{0,61}[A-Za-z0-9])?$/.test(label)||
          label.slice(2,4)==='--'&&!label.toLowerCase().startsWith('xn--')||!allowedALabel(label)))return null;
        if(url.hostname.toLowerCase()!==host.toLowerCase())return null;
      }
      return raw; // Raw representation is part of the canonical contract.
    }
    if(/^mailto:/i.test(raw)) {
      const recipient=raw.slice(7).split(/[?#]/,1)[0];
      if(!recipient||recipient.startsWith('/')||/%0[ad]/i.test(raw))return null;
      if(new URL(raw).protocol!=='mailto:')return null;
      return raw;
    }
  } catch { /* fail closed */ }
  return null;
}
function canonicalMarks(marks) {
  if(!Array.isArray(marks)||marks.length>RICH_LIMITS.marks_per_run)fail();
  const types=new Set();
  const output=marks.map(mark=>{
    if(!object(mark)||!markOrder.includes(mark.type)||types.has(mark.type))fail();
    types.add(mark.type);
    if(mark.type==='link'){
      keys(mark,['type','href'],['title']);
      const href=safeRichHref(mark.href);
      if(!href)fail();
      const title=mark.title==null?undefined:string(mark.title,RICH_LIMITS.title_codepoints);
      return {type:'link',href,...(title===undefined?{}:{title})};
    }
    keys(mark,['type']);return {type:mark.type};
  });
  if(types.has('code')&&types.has('link'))fail();
  return output.sort((a,b)=>markOrder.indexOf(a.type)-markOrder.indexOf(b.type));
}
function sameMarks(a,b){return canonicalStringify(a)===canonicalStringify(b);}
function normalizeRuns(runs,budget) {
  if(!Array.isArray(runs))fail();
  budget.runs+=runs.length;
  if(budget.runs>RICH_LIMITS.runs_total)fail();
  const output=[];
  for(const run of runs){
    keys(run,['text','marks']);
    const text=string(run.text,RICH_LIMITS.plain_codepoints,true);
    if((budget.text+=scalarLength(text))>RICH_LIMITS.plain_codepoints)fail();
    const marks=canonicalMarks(run.marks);
    if(marks.some(mark=>mark.type==='link')&&++budget.links>RICH_LIMITS.link_runs_raw)fail();
    // Count before merging/dropping empty runs.
    if(!text)continue;
    const previous=output.at(-1);
    if(previous&&sameMarks(previous.marks,marks))previous.text+=text;
    else output.push({text,marks});
  }
  return output;
}
export function canonicalStringify(value) {
  if(Array.isArray(value))return '['+value.map(canonicalStringify).join(',')+']';
  if(object(value))return '{'+Object.keys(value).sort().map(key=>JSON.stringify(key)+':'+canonicalStringify(value[key])).join(',')+'}';
  return JSON.stringify(value);
}
function runsText(runs){return runs.map(run=>run.text).join('');}
function projectCanonical(doc){
  return doc.blocks.map(block=>block.type==='paragraph'?runsText(block.runs)
    :block.type==='code_block'?block.text:block.type==='image'?'[Image]'+(block.caption?' '+block.caption:''):block.items.map(item=>runsText(item.runs)).join('\n')).join('\n');
}
export function canonicalizeRich(input) {
  keys(input,['blocks']);
  if(!Array.isArray(input.blocks)||!input.blocks.length||input.blocks.length>RICH_LIMITS.blocks)fail();
  const budget={runs:0,links:0,items:0,text:0},images=new Set();
  const blocks=input.blocks.map(block=>{
    if(!object(block))fail();
    if(block.type==='image'){
      keys(block,['type','attachment_id'],['size','align','alt','caption']);
      const {attachment_id, size='m', align='center'}=block;
      if(!Number.isInteger(attachment_id)||attachment_id<1||attachment_id>2147483647||
        images.has(attachment_id)||images.size>=10||!['s','m','l','full'].includes(size)||!['left','center','right'].includes(align))fail();
      images.add(attachment_id);
      const alt=block.alt==null?undefined:string(block.alt,256);
      const caption=block.caption==null?undefined:string(block.caption,1024,true);
      return {type:'image',attachment_id,size,align,...(alt===undefined?{}:{alt}),...(caption===undefined?{}:{caption})};
    }
    if(block.type==='paragraph'){
      keys(block,['type','runs']);
      return {type:'paragraph',runs:normalizeRuns(block.runs,budget)};
    }
    if(block.type==='code_block'){
      keys(block,['type','text'],['language']);
      const text=string(block.text,RICH_LIMITS.plain_codepoints,true);
      if((budget.text+=scalarLength(text))>RICH_LIMITS.plain_codepoints)fail();
      if(block.language!=null&&(typeof block.language!=='string'||!/^[a-z0-9_+-]{1,32}$/.test(block.language)))fail();
      return {type:'code_block',text,...(block.language==null?{}:{language:block.language})};
    }
    if(block.type==='bullet_list'||block.type==='ordered_list'){
      const ordered=block.type==='ordered_list';
      keys(block,ordered?['type','start','items']:['type','items']);
      if(ordered&&(!Number.isInteger(block.start)||block.start<1||block.start>999999999))fail();
      if(!Array.isArray(block.items)||!block.items.length||(budget.items+=block.items.length)>RICH_LIMITS.list_items_total)fail();
      const items=block.items.map(item=>{keys(item,['runs']);return {runs:normalizeRuns(item.runs,budget)};});
      return {type:block.type,...(ordered?{start:block.start}:{}),items};
    }
    fail();
  });
  const doc={blocks};
  const content=projectCanonical(doc);
  if(scalarLength(content)>RICH_LIMITS.plain_codepoints||new TextEncoder().encode(canonicalStringify(doc)).length>RICH_LIMITS.canonical_utf8_bytes)fail();
  if(eligibleRichMentionCount(doc,RICH_LIMITS.mention_occurrences)>RICH_LIMITS.mention_occurrences)throw Object.assign(new TypeError('Rich mention limit'),{code:'mention_limit'});
  return {doc,content};
}
export function richDraft(input){
  const {doc,content}=canonicalizeRich(input);
  return {format:RICH_FORMAT,rich_content:doc,content};
}
export function blankRich(){return {blocks:[{type:'paragraph',runs:[]}]};}
export function richRenderable(message) {
  if(message?.content_format!==RICH_FORMAT)return null;
  try {
    const {doc,content}=canonicalizeRich(message.rich_content);
    if(typeof message.content!=='string'||content!==message.content)return null;
    return doc;
  }catch{return null;}
}
export function richQuote(message) {
  const projection=typeof message?.content==='string'?message.content:'';
  return {content:scalarSlice(projection,0,120),...(isFormattedMessage(message)?{content_format:message.content_format}:{})};
}

export function richFields(message) {
  if(message?.content_format==null)return {};
  const result={content_format:message.content_format};
  for(const field of ['rich_content','content_revision','rich_mentions'])result[field]=message[field];
  return result;
}
export function quoteContent(message) {
  return message?.content_format!=null?richQuote(message):{content:(message?.content||'').slice(0,120)};
}
export function isFormattedMessage(message){return message?.content_format!=null&&message.content_format!=='markdown-v1';}

/** Only IDs resolved from this message's authorized server-side attachment list.
 * An invalid rich document must leave ordinary attachment display untouched. */
export function richImageAttachment(message,id){
  if(!Number.isInteger(id)||!Array.isArray(message?.attachments))return null;
  const item=message.attachments.find(item=>item?.id===id);
  return item&&typeof item.url==='string'&&/^\/media\/[A-Za-z0-9._/-]+$/.test(item.url)&&
    !item.url.split('/').some(part=>part==='.'||part==='..')&&/\.(?:jpg|jpeg|png|gif|webp|heic|heif)$/i.test(item.url)?item:null;
}
export function richReferencedAttachmentIds(message){
  const doc=richRenderable(message);
  return new Set((doc?.blocks||[]).filter(block=>block.type==='image'&&richImageAttachment(message,block.attachment_id)).map(block=>block.attachment_id));
}
/** All requested image IDs; caller validates them against staged media before sending. */
export function richImageAttachmentIds(doc){
  return new Set(canonicalizeRich(doc).doc.blocks.filter(block=>block.type==='image').map(block=>block.attachment_id));
}
