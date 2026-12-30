import { Fragment } from 'prosemirror-model';
import { NodeSelection,Selection } from 'prosemirror-state';
import { canonicalizeRich } from './richContent.js';
import { pmToRich } from './richProseMirror.js';

export function findRichImage(doc,id){
  let found=null;
  doc.forEach((node,pos)=>{if(node.type.name==='image'&&node.attrs.attachment_id===id)found={node,pos};});
  return found;
}
function checked(tr){pmToRich(tr.doc);return tr;}
export function insertRichImage(state,attrs){
  if(findRichImage(state.doc,attrs.attachment_id))return null;
  const {schema,selection}=state;
  const canonical=canonicalizeRich({blocks:[{...attrs,type:'image'}]}).doc.blocks[0];
  const node=schema.nodes.image.create(canonical);
  // A text selection in a paragraph splits that paragraph. For a list or
  // code block insert after the enclosing block rather than breaking it.
  let tr=state.tr;
  if(selection.$from.depth>0&&selection.$from.node(1).type!==schema.nodes.paragraph){
    tr.insert(selection.$from.after(1),node);
  }else if(selection instanceof NodeSelection){
    tr.insert(selection.to,node);
  }else{
    tr.replaceSelectionWith(node,false);
  }
  const found=findRichImage(tr.doc,attrs.attachment_id);
  if(!found)return null;
  const end=found.pos+found.node.nodeSize;
  if(end===tr.doc.content.size)tr.insert(end,schema.nodes.paragraph.create());
  return checked(tr.setSelection(Selection.near(tr.doc.resolve(end),1)));
}
export function removeRichImage(state,id){
  const found=findRichImage(state.doc,id);
  if(!found)return null;
  const {node,pos}=found;
  const replacement=state.doc.childCount===1?state.schema.nodes.paragraph.create():Fragment.empty;
  return checked(state.tr.replaceWith(pos,pos+node.nodeSize,replacement));
}
export function updateRichImage(state,id,changes){
  const found=findRichImage(state.doc,id);
  if(!found)return null;
  const tr=state.tr.setNodeMarkup(found.pos,null,{...found.node.attrs,...changes});
  return checked(tr.setSelection(NodeSelection.create(tr.doc,found.pos)));
}
export function moveRichImage(state,id,direction){
  const found=findRichImage(state.doc,id);
  if(!found||![-1,1].includes(direction))return null;
  const adjacent=direction<0?state.doc.resolve(found.pos).nodeBefore:state.doc.resolve(found.pos+found.node.nodeSize).nodeAfter;
  if(!adjacent)return null;
  const from=direction<0?found.pos-adjacent.nodeSize:found.pos;
  const nodes=direction<0?[found.node,adjacent]:[adjacent,found.node];
  const tr=state.tr.replaceWith(from,from+adjacent.nodeSize+found.node.nodeSize,Fragment.fromArray(nodes));
  const pos=findRichImage(tr.doc,id).pos;
  return checked(tr.setSelection(NodeSelection.create(tr.doc,pos)));
}
