import { inlineTokens, splitCodeBlocks } from './messageMarkup.js';
import { RICH_FORMAT, richRenderable } from './richContent.js';

// Public detail pages only. No short links, media URLs, arbitrary query,
// redirects, encoded paths or lookalike domains are used for provider lookup.
export function parseGiphyPermalink(value) {
  if(typeof value!=='string'||value.length>300||value!==value.trim())return null;
  const match=/^https:\/\/(?:www\.)?giphy\.com\/gifs\/([A-Za-z0-9]+(?:-[A-Za-z0-9]+)*)\/?$/.exec(value);
  if(!match)return null;
  const id=match[1].split('-').at(-1);
  return id.length<=128?Object.freeze({id,url:value}):null;
}

// The existing visible link renderers recognize raw Markdown URL tokens and
// rich link marks. Do not look for evidence in code, captions or hidden labels.
export function messageGiphyLinks(message) {
  if(!message||typeof message.content!=='string'||!message.content.includes('giphy.com/gifs/'))return [];
  const found=new Map();
  function add(text,href) {
    if(text!==href)return;
    const link=parseGiphyPermalink(href);
    if(link&&!found.has(link.id)&&found.size<3)found.set(link.id,link);
  }
  function markdown(tokens) {
    for(const token of tokens) {
      if(token?.type==='link')add(token.text,token.href);
      else if(Array.isArray(token?.children))markdown(token.children);
    }
  }
  function runs(runs) {
    let href=null,text='';
    function finish(){if(href)add(text,href);href=null;text='';}
    for(const run of runs){
      const link=run.marks.find(mark=>mark.type==='link');
      if(!link||run.marks.some(mark=>mark.type==='code')){finish();continue;}
      if(href!==link.href)finish();
      href=link.href;text+=run.text;
    }
    finish();
  }
  if(message.content_format===RICH_FORMAT) {
    const doc=richRenderable(message);
    if(!doc)return [];
    for(const block of doc.blocks) {
      if(block.type==='paragraph')runs(block.runs);
      else if(block.type==='ordered_list'||block.type==='bullet_list')for(const item of block.items)runs(item.runs);
    }
  } else if(!message.content_format||message.content_format==='markdown-v1') {
    for(const block of splitCodeBlocks(message.content))if(block.type!=='code')markdown(inlineTokens(block.content));
  }
  return [...found.values()];
}
