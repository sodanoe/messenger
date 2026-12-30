import { Fragment } from 'prosemirror-model';
import { NodeSelection,Selection } from 'prosemirror-state';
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
  const node=schema.nodes.image.create(attrs);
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
  const nodes=[];state.doc.forEach(node=>nodes.push(node));
  const index=nodes.indexOf(found.node),other=index+direction;
  if(other<0||other>=nodes.length)return null;
  [nodes[index],nodes[other]]=[nodes[other],nodes[index]];
  const tr=state.tr.replaceWith(0,state.doc.content.size,Fragment.fromArray(nodes));
  const pos=findRichImage(tr.doc,id).pos;
  return checked(tr.setSelection(NodeSelection.create(tr.doc,pos)));
}
