import { Fragment,Slice } from 'prosemirror-model';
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

/** PM slices are an internal clipboard transport only, never persisted or
 * accepted as HTML. The final candidate is checked against the exact wire
 * model, and every copied image must be in the recipient's current media. */
export function imageClipboardSlice(state){
  const slice=state.selection.content();
  let hasImage=false;
  slice.content.descendants(node=>{if(node.type.name==='image')hasImage=true;});
  return hasImage?slice.toJSON():null;
}
export function pasteImageClipboardSlice(state,json,allowedId){
  // Bound clipboard JSON independently of the final document.
  if(!json||JSON.stringify(json).length>196608||
    !Number.isInteger(json.openStart??0)||!Number.isInteger(json.openEnd??0)||
    (json.openStart??0)<0||(json.openEnd??0)<0||(json.openStart??0)>3||(json.openEnd??0)>3)return null;
  const slice=Slice.fromJSON(state.schema,json);
  let count=0,authorized=true;
  slice.content.descendants(node=>{
    if(node.type.name==='image'){
      count++;if(!allowedId(node.attrs.attachment_id))authorized=false;
    }
  });
  if(!authorized||!count||count>10)return null;
  // Validate node attrs/content before fitting; open slices may contain
  // partial list items, which only the resulting wire document can validate.
  const tr=state.tr.replaceSelection(slice);
  if(tr.doc.lastChild.type.name==='image')tr.insert(tr.doc.content.size,state.schema.nodes.paragraph.create());
  return checked(tr);
}
