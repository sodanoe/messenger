/** Commands are model-based. In particular whitespace is real styled text;
 * ProseMirror's default toggleMark strips edge whitespace from ranges. */
function incompatible(type){
  return type.name==='link'?'code':type.name==='code'?'link':null;
}
export function richMarkState(state,type){
  const selection=state.selection;
  const conflict=incompatible(type);
  if(selection.empty){
    const cursor=selection.$cursor;
    if(!cursor||!cursor.parent.type.allowsMarkType(type))return {enabled:false,active:false,mixed:false};
    const marks=state.storedMarks||cursor.marks();
    return {enabled:!marks.some(mark=>mark.type.name===conflict),active:Boolean(type.isInSet(marks)),mixed:false};
  }
  let present=false,absent=false,blocked=false;
  for(const range of selection.ranges){
    const from=range.$from.pos,to=range.$to.pos;
    state.doc.nodesBetween(from,to,(node,pos,parent)=>{
      if(!node.isText||!parent?.type.allowsMarkType(type)||Math.max(pos,from)>=Math.min(pos+node.nodeSize,to))return;
      if(type.isInSet(node.marks))present=true;else absent=true;
      if(node.marks.some(mark=>mark.type.name===conflict))blocked=true;
    });
  }
  return {enabled:(present||absent)&&!blocked,active:present&&!absent,mixed:present&&absent};
}
export function toggleRichMark(state,dispatch,type,attrs=null){
  const flag=richMarkState(state,type);
  if(!flag.enabled)return false;
  if(!dispatch)return true;
  const tr=state.tr;
  if(state.selection.empty){
    if(flag.active)tr.removeStoredMark(type);else tr.addStoredMark(type.create(attrs));
  }else{
    for(const range of state.selection.ranges){
      const from=range.$from.pos,to=range.$to.pos;
      // Selection including its literal leading/trailing spaces is intentional.
      if(flag.active)tr.removeMark(from,to,type);else tr.addMark(from,to,type.create(attrs));
    }
  }
  dispatch(tr.scrollIntoView());
  return true;
}

export function selectionLink(state){
  const {schema,doc}=state;
  let {from,to,$from,$to,empty}=state.selection;
  // Browser Select All may be represented as a document selection, not a
  // TextSelection. A single paragraph still has one exact editable label.
  if(from===0&&to===doc.content.size&&doc.childCount===1&&doc.firstChild.type===schema.nodes.paragraph){
    from=1;to=doc.content.size-1;$from=doc.resolve(from);$to=doc.resolve(to);empty=from===to;
  }
  if(!$from.sameParent($to)||$from.parent.type!==schema.nodes.paragraph)return null;
  const flag=richMarkState(state,schema.marks.link);
  if(!flag.enabled)return null;
  let start=from,end=to,existing=null;
  if(empty){
    // Expand a collapsed caret within an existing contiguous link.
    const marks=$from.marks();
    existing=schema.marks.link.isInSet(marks)||schema.marks.link.isInSet($from.nodeBefore?.marks||[])||
      schema.marks.link.isInSet($from.nodeAfter?.marks||[]);
    if(existing){
      const offset=$from.parentOffset;
      let first=null,last=null;
      $from.parent.forEach((node,at)=>{
        if(schema.marks.link.isInSet(node.marks)?.eq(existing)){
          if(first===null||last!==at){first=at;last=at+node.nodeSize;}
          else last=at+node.nodeSize;
          if(first<=offset&&offset<=last){start=$from.start()+first;end=$from.start()+last;}
        }else{first=null;last=null;}
      });
    }
  }else{
    state.doc.nodesBetween(from,to,node=>{
      if(!existing&&node.isText)existing=schema.marks.link.isInSet(node.marks)||null;
    });
  }
  return {doc:state.doc,start,end,text:state.doc.textBetween(start,end,'\n'),
    href:existing?.attrs.href||'',title:existing?.attrs.title||'',existing:Boolean(existing)};
}
