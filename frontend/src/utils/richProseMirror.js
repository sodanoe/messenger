/** Pure conversion between rich-v1 and our bounded ProseMirror node JSON.
 * Runtime PM Schema/EditorView loads only with the rich editor.
 */
import { canonicalizeRich } from './richContent.js';
const fail=()=>{throw new TypeError('Unsupported rich editor document');};
function pmMark(mark){
  const {type,href,title}=mark;
  return type==='link'?{type,attrs:{href,title:title??null}}:{type};
}
function pmRuns(runs){
  return runs.map(run=>({type:'text',text:run.text,...(run.marks.length?{marks:run.marks.map(pmMark)}:{})}));
}
function paragraph(runs){return {type:'paragraph',content:pmRuns(runs)};}
export function richToPM(input) {
  const {doc}=canonicalizeRich(input);
  return {type:'doc',content:doc.blocks.map(block=>{
    if(block.type==='paragraph')return paragraph(block.runs);
    if(block.type==='image'){const {type,...attrs}=block;return {type,attrs:{alt:null,caption:null,...attrs}};}
    if(block.type==='code_block')return {type:'code_block',attrs:{language:block.language??null},content:block.text?[{type:'text',text:block.text}]:[]};
    return {type:block.type,...(block.type==='ordered_list'?{attrs:{start:block.start}}:{}),
      content:block.items.map(item=>({type:'list_item',content:[paragraph(item.runs)]}))};
  })};
}
function exactKeys(node,allowed){
  if(!node||typeof node!=='object'||Array.isArray(node)||Object.keys(node).some(key=>!allowed.includes(key)))fail();
}
function content(node){
  const children=node.content??[];
  if(!Array.isArray(children))fail();return children;
}
function wireMark(mark){
  exactKeys(mark,['type','attrs']);
  if(mark.type==='link'){
    exactKeys(mark.attrs,['href','title']);
    return {type:'link',href:mark.attrs.href,...(mark.attrs.title==null?{}:{title:mark.attrs.title})};
  }
  if(mark.attrs!=null)fail();
  return {type:mark.type};
}
function wireRuns(node){
  exactKeys(node,['type','content']);
  if(node.type!=='paragraph')fail();
  return content(node).map(child=>{
    exactKeys(child,['type','text','marks']);
    if(child.type!=='text'||typeof child.text!=='string'||!Array.isArray(child.marks??[]))fail();
    return {text:child.text,marks:(child.marks??[]).map(wireMark)};
  });
}
export function pmToRich(pm){
  if(pm?.toJSON)pm=pm.toJSON();
  exactKeys(pm,['type','content']);
  if(pm.type!=='doc')fail();
  const blocks=content(pm).map(block=>{
    if(block.type==='paragraph')return {type:'paragraph',runs:wireRuns(block)};
    if(block.type==='image'){
      exactKeys(block,['type','attrs']);
      exactKeys(block.attrs,['attachment_id','size','align','alt','caption']);
      return {type:'image',...block.attrs};
    }
    if(block.type==='code_block'){
      exactKeys(block,['type','attrs','content']);
      if(block.attrs!=null)exactKeys(block.attrs,['language']);
      const text=content(block).map(child=>{
        exactKeys(child,['type','text']);
        if(child.type!=='text'||typeof child.text!=='string')fail();return child.text;
      }).join('');
      return {type:'code_block',text,...(block.attrs?.language==null?{}:{language:block.attrs.language})};
    }
    if(block.type!=='ordered_list'&&block.type!=='bullet_list')fail();
    exactKeys(block,['type','attrs','content']);
    const ordered=block.type==='ordered_list';
    if(ordered)exactKeys(block.attrs,['start']);else if(block.attrs!=null)fail();
    const items=content(block).map(item=>{
      exactKeys(item,['type','content']);
      const children=content(item);
      if(item.type!=='list_item'||children.length!==1)fail();
      return {runs:wireRuns(children[0])};
    });
    return {type:block.type,...(ordered?{start:block.attrs.start}:{}),items};
  });
  return canonicalizeRich({blocks});
}
