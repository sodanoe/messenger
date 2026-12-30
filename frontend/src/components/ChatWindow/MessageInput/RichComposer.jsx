import { useLayoutEffect,useRef,useState } from 'react';
import { createRoot } from 'react-dom/client';
import { usePrivateImage } from '../../../hooks/usePrivateImage';
import { Schema,Fragment } from 'prosemirror-model';
import { EditorState,TextSelection,NodeSelection,Selection } from 'prosemirror-state';
import { EditorView } from 'prosemirror-view';
import { baseKeymap,setBlockType,chainCommands } from 'prosemirror-commands';
import { history,undo,redo,closeHistory } from 'prosemirror-history';
import { keymap } from 'prosemirror-keymap';
import { wrapInList,splitListItem,liftListItem } from 'prosemirror-schema-list';
import { createRichSchema } from '../../../utils/richPMSchema';
import { richInputPlugin } from '../../../utils/richInputPlugin';
import { richToPM,pmToRich } from '../../../utils/richProseMirror';
import { insertRichImage,removeRichImage,updateRichImage,moveRichImage,imageClipboardSlice,pasteImageClipboardSlice } from '../../../utils/richPMImages';
import { richMarkState,toggleRichMark,selectionLink } from '../../../utils/richPMCommands';
import { blankRich,normalizePastedText,safeRichHref,richDraft,richImageAttachment } from '../../../utils/richContent';
import { tr } from '../../../i18n';
import { parseGiphyPermalink } from '../../../utils/giphyPermalink';
import styles from './RichComposer.module.css';

const schema=createRichSchema(Schema);
const actions={bold:'bold',italic:'italic',strike:'strike',code:'code',link:'link'};
const clipboardFile=event=>Array.from(event.clipboardData?.items||[]).some(item=>item.kind==='file');
function structured(state){
  if(state.selection instanceof NodeSelection&&state.selection.node.type===schema.nodes.image)return true;
  const pos=state.selection.$from;
  for(let depth=pos.depth;depth>0;depth--)if(['list_item','code_block'].includes(pos.node(depth).type.name))return true;
  return false;
}
function mentionContext(state){
  const {empty,$from}=state.selection;
  if(!empty||$from.parent.type!==schema.nodes.paragraph)return null;
  let before='',blockStart=$from.start();
  // Only the contiguous eligible text immediately before the caret. Code/link
  // is a delimiter without inventing hidden characters in the document.
  $from.parent.forEach((node,offset)=>{
    if(offset>=$from.parentOffset||!node.isText)return;
    const length=Math.min(node.nodeSize,$from.parentOffset-offset);
    if(node.marks.some(mark=>mark.type.name==='code'||mark.type.name==='link')){
      before='';blockStart=$from.start()+offset+length;
    }else before+=node.text.slice(0,length);
  });
  // Do not suggest a partial mention immediately following an excluded run.
  if(blockStart>$from.start()&&before.startsWith('@')){
    const prior=$from.parent.textContent.slice(blockStart-$from.start()-1,blockStart-$from.start());
    if(/[\p{L}\p{N}_.+\-/@\\#%=?!&]/u.test(prior))return null;
  }
  return {text:before,caret:before.length,start:blockStart,position:$from.pos};
}
function activeList(state){
  const {$from,$to}=state.selection;
  for(let depth=$from.depth;depth>0;depth--){
    const node=$from.node(depth);
    if(node.type===schema.nodes.bullet_list||node.type===schema.nodes.ordered_list){
      const pos=$from.before(depth);
      if($to.pos<pos+node.nodeSize)return {node,pos};
    }
  }
  return null;
}
function activeBlock(state,type){
  const pos=state.selection.$from;
  for(let depth=pos.depth;depth>0;depth--)if(pos.node(depth).type===type)return true;
  return false;
}
function ImagePreview({attrs,attachments}){
  const attachment=richImageAttachment({attachments},attrs.attachment_id);
  const src=usePrivateImage(attachment?.url);
  return <>
    {src?<img src={src} alt={attrs.alt??attachment?.original_name??tr('Фото')} draggable={false}/>:
      <span>📷 {attachment?.original_name||'#'+attrs.attachment_id}</span>}
    {attrs.caption!==null&&<figcaption>{attrs.caption}</figcaption>}
  </>;
}
function sameBookmark(view,dialog){return view.state.doc===dialog.doc;}
export default function RichComposer({inputRef,draft,placeholder,disabled,ariaProps,snapshot,attachments,
  onInput,onSelection,onKeyDown,onBlur,onLimit}){
  const host=useRef(null),instance=useRef(null),callbacks=useRef(null);
  const initial=useRef({draft,placeholder,disabled,ariaProps,snapshot,attachments});
  const [image,setImage]=useState(null);
  const [dialog,setDialog]=useState(null),[linkError,setLinkError]=useState('');
  useLayoutEffect(()=>{callbacks.current={onInput,onSelection,onKeyDown,onBlur,onLimit};});
  const openLink=selection=>{
    if(!selection)return;
    setLinkError('');setDialog({...selection,label:selection.text});
  };
  useLayoutEffect(()=>{
    const config=initial.current;
    let view;
    const imageViews=new Set();
    const makeState=wire=>EditorState.create({
      schema,doc:schema.nodeFromJSON(richToPM(wire)),
      plugins:[history(),richInputPlugin(),keymap({'Mod-z':undo,'Mod-Shift-z':redo,'Ctrl-y':redo,
        Enter:chainCommands(splitListItem(schema.nodes.list_item),liftListItem(schema.nodes.list_item))}),keymap(baseKeymap)],
    });
    const attrs=options=>({doc})=>({role:'textbox','aria-multiline':'true','aria-label':options.placeholder||tr('Сообщение…'),
      'aria-placeholder':options.placeholder||'',
      'data-empty':String(doc.childCount===1&&doc.firstChild.type===schema.nodes.paragraph&&!doc.firstChild.content.size),
      'aria-disabled':String(options.disabled),spellcheck:'true','data-placeholder':options.placeholder||'',...options.ariaProps});
    const notify=()=>{
      const selection=view.state.selection;
      setImage(selection instanceof NodeSelection&&selection.node.type===schema.nodes.image?selection.node.attrs:null);
      callbacks.current.onSelection?.();
    };
    const applyImage=(fn,boundary=true)=>{
      if(adapter.disabled||view.composing)return false;
      try{const trn=fn();if(!trn)return false;view.dispatch(boundary?closeHistory(trn):trn);return true;}
      catch(error){callbacks.current.onLimit?.(error);return false;}
    };
    const allowedId=id=>Array.isArray(instance.current?.config.attachments)&&instance.current.config.attachments.some(item=>item?.id===id);
    function dispatchTransaction(transaction){
      const next=view.state.apply(transaction);
      let value;
      if(transaction.docChanged){
        try{value=pmToRich(next.doc);}
        catch(error){callbacks.current.onLimit?.(error);return;}
      }
      view.updateState(next);
      // PM transactions own selection; never force React-controlled selection.
      if(value)callbacks.current.onInput?.(value.doc);
      notify();
    }
    const adapter={
      rich:true,visual:true,
      get disabled(){return instance.current?.config.disabled===true;},
      get value(){return pmToRich(view.state.doc).content;},
      getSnapshot(){return richDraft(pmToRich(view.state.doc).doc);},
      getMentionContext:()=>mentionContext(view.state),
      isStructural:()=>structured(view.state),
      focus(){view.focus();},blur(){view.dom.blur();},hasFocus(){return view.hasFocus();},isComposing(){return view.composing;},
      replaceRich(doc){
        const next=makeState(doc);
        if(next.doc.eq(view.state.doc))return;
        view.updateState(next.apply(next.tr.setSelection(Selection.atEnd(next.doc))));callbacks.current.onInput?.(doc);notify();
      },
      insertRichImage(id){
        if(!allowedId(id))return false;
        const result=applyImage(()=>insertRichImage(view.state,{attachment_id:id}));
        if(result)view.focus();
        return result;
      },
      removeRichImage(id){return applyImage(()=>removeRichImage(view.state,id));},
      editRichImage(id,changes){return applyImage(()=>updateRichImage(view.state,id,changes),false);},
      moveRichImage(id,direction){return applyImage(()=>moveRichImage(view.state,id,direction));},
      insertRichText(text){
        if(this.disabled||view.composing)return false;
        view.dispatch(closeHistory(view.state.tr.insertText(normalizePastedText(text))));
        return true;
      },
      insertRichLink(url){
        if(this.disabled||view.composing||!parseGiphyPermalink(url))return false;
        const {selection}=view.state;
        if(!(selection instanceof TextSelection)||!selection.$from.sameParent(selection.$to)||
          selection.$from.parent.type!==schema.nodes.paragraph)return false;
        const {from,to,$from,$to}=selection;
        const before=$from.parent.textBetween(0,$from.parentOffset);
        const after=$to.parent.textBetween($to.parentOffset,$to.parent.content.size);
        const nodes=[];
        if(before&&!/\s$/u.test(before))nodes.push(schema.text(' '));
        nodes.push(schema.text(url,[schema.marks.link.create({href:url,title:null})]));
        if(after&&!/^\s/u.test(after))nodes.push(schema.text(' '));
        try {
          let transaction=view.state.tr.replaceWith(from,to,Fragment.fromArray(nodes));
          transaction=transaction.setSelection(TextSelection.create(transaction.doc,from+nodes.reduce((sum,node)=>sum+node.nodeSize,0))).setStoredMarks([]);
          pmToRich(transaction.doc); // check canonical budget before committing
          view.dispatch(closeHistory(transaction));
          return true;
        }catch(error){callbacks.current.onLimit?.(error);return false;}
      },
      insertRichMention(context,match,token){
        if(this.disabled||view.composing)return false;
        const live=mentionContext(view.state);
        if(!live||live.position!==context.position||live.start!==context.start||live.text!==context.text)return false;
        const from=live.start+match.start,to=live.start+match.end;
        // Match revalidated in controller; parent text decides whether a
        // separator is already present, and literal token remains visible.
        const tail=view.state.selection.$from.parent.textContent.slice(view.state.selection.$from.parentOffset);
        const suffix=/^\s/u.test(tail)?'':' ';
        let trn=view.state.tr.insertText(token+suffix,from,to);
        if(!suffix&&tail.startsWith(' '))trn=trn.setSelection(TextSelection.create(trn.doc,from+token.length+1));
        view.dispatch(closeHistory(trn));return true;
      },
      markState(action){
        if(actions[action]){
          const flag=richMarkState(view.state,schema.marks[actions[action]]);
          return action==='link'?{...flag,enabled:flag.enabled&&Boolean(selectionLink(view.state))}:flag;
        }
        const type=action==='block'?schema.nodes.code_block:action==='ul'?schema.nodes.bullet_list:schema.nodes.ordered_list;
        return {enabled:!structured(view.state)||activeBlock(view.state,type)||(action!=='block'&&Boolean(activeList(view.state))),active:activeBlock(view.state,type),mixed:false};
      },
      applyRichCommand(action){
        if(this.disabled||view.composing)return false;
        const dispatch=trn=>view.dispatch(closeHistory(trn));
        if(action==='link'){const selection=selectionLink(view.state);if(!selection)return false;openLink(selection);return true;}
        if(actions[action])return toggleRichMark(view.state,dispatch,schema.marks[actions[action]]);
        if(action==='block'){
          const type=activeBlock(view.state,schema.nodes.code_block)?schema.nodes.paragraph:schema.nodes.code_block;
          return setBlockType(type)(view.state,dispatch);
        }
        if(action==='ul'||action==='ol'){
          const type=action==='ul'?schema.nodes.bullet_list:schema.nodes.ordered_list;
          if(activeBlock(view.state,type))return liftListItem(schema.nodes.list_item)(view.state,dispatch);
          const list=activeList(view.state);
          if(list){dispatch(view.state.tr.setNodeMarkup(list.pos,type,type===schema.nodes.ordered_list?{start:1}:null));return true;}
          if(structured(view.state))return false;
          return wrapInList(type)(view.state,dispatch);
        }
        return false;
      },
    };
    view=new EditorView(host.current,{
      state:makeState(config.draft?.rich_content||blankRich()),dispatchTransaction,
      nodeViews:{
        image(node){
          const dom=document.createElement('figure');
          dom.contentEditable='false';
          const root=createRoot(dom);
          let current=node;
          const render=()=>{
            const attrs=current.attrs;
            dom.dataset.richImage=String(attrs.attachment_id);
            dom.dataset.size=attrs.size;dom.dataset.align=attrs.align;
            root.render(<ImagePreview attrs={attrs} attachments={instance.current?.config.attachments??config.attachments}/>);
          };
          imageViews.add(render);render();
          return {dom,update(next){
            if(next.type!==current.type)return false;
            current=next;render();return true;
          },selectNode(){dom.classList.add('ProseMirror-selectednode');},
          deselectNode(){dom.classList.remove('ProseMirror-selectednode');},ignoreMutation(){return true;},
          destroy(){imageViews.delete(render);queueMicrotask(()=>root.unmount());}};
        },
      },
      editable:()=>!instance.current?.config.disabled,attributes:attrs(config),
      handleKeyDown(_view,event){
        if(event.isComposing||event.keyCode===229||view.composing)return false;
        callbacks.current.onKeyDown?.({key:event.key,ctrlKey:event.ctrlKey,metaKey:event.metaKey,
          shiftKey:event.shiftKey,altKey:event.altKey,nativeEvent:event,preventDefault:()=>event.preventDefault(),
          stopPropagation:()=>event.stopPropagation()});
        if(event.defaultPrevented)return true;
        if(event.key==='Enter'&&event.shiftKey&&!event.altKey&&!event.ctrlKey&&!event.metaKey){
          event.preventDefault();adapter.insertRichText('\n');return true;
        }
        return false;
      },
      // Run before PM clipboard DOM parsing. Never parse outside HTML or
      // resolve a remote image. Files bubble to the existing scope handler.
      handleDOMEvents:{
        paste(_view,event){
          if(clipboardFile(event)){event.preventDefault();return true;}
          event.preventDefault();event.stopPropagation();
          try{
            const serialized=event.clipboardData?.getData('application/x-messenger-rich-image-slice');
            if(serialized&&serialized.length<=196608){
              const data=JSON.parse(serialized);
              const success=applyImage(()=>pasteImageClipboardSlice(view.state,data,allowedId));
              if(success)return true;
            }
            const internal=JSON.parse(event.clipboardData?.getData('application/x-messenger-rich-image')||'null');
            if(internal&&allowedId(internal.attachment_id)){applyImage(()=>insertRichImage(view.state,internal));return true;}
          }catch{/* External data remains plain text. */}
          const text=event.clipboardData?.getData('text/plain')||'';
          if(text)adapter.insertRichText(text);
          return true;
        },
        drop(_view,event){if(event.dataTransfer?.files?.length){event.preventDefault();return true;}event.preventDefault();event.stopPropagation();return true;},
        copy(_view,event){
          if(!view.state.selection.empty&&event.clipboardData){
            const {from,to}=view.state.selection;
            const chosen=view.state.selection;
            const slice=imageClipboardSlice(view.state);
            if(slice)event.clipboardData.setData('application/x-messenger-rich-image-slice',JSON.stringify(slice));
            if(chosen instanceof NodeSelection&&chosen.node.type===schema.nodes.image){
              event.clipboardData.setData('application/x-messenger-rich-image',JSON.stringify(chosen.node.attrs));
            }
            event.clipboardData.setData('text/plain',from<=1&&to>=view.state.doc.content.size-1?pmToRich(view.state.doc).content:view.state.doc.textBetween(from,to,'\n'));
            event.preventDefault();return true;
          }
          return false;
        },
        cut(_view,event){
          if(!adapter.disabled&&!view.composing&&!view.state.selection.empty&&event.clipboardData){
            const {from,to}=view.state.selection;
            const chosen=view.state.selection;
            const slice=imageClipboardSlice(view.state);
            if(slice)event.clipboardData.setData('application/x-messenger-rich-image-slice',JSON.stringify(slice));
            if(chosen instanceof NodeSelection&&chosen.node.type===schema.nodes.image){
              event.clipboardData.setData('application/x-messenger-rich-image',JSON.stringify(chosen.node.attrs));
            }
            event.clipboardData.setData('text/plain',from<=1&&to>=view.state.doc.content.size-1?pmToRich(view.state.doc).content:view.state.doc.textBetween(from,to,'\n'));
            event.preventDefault();
            if(chosen instanceof NodeSelection&&chosen.node.type===schema.nodes.image)adapter.removeRichImage(chosen.node.attrs.attachment_id);
            else view.dispatch(closeHistory(view.state.tr.deleteSelection()));
            return true;
          }
          return false;
        },
        click(_view,event){if(event.target.closest?.('a'))event.preventDefault();return false;},
        blur(){callbacks.current.onBlur?.();return false;},
      },
    });
    instance.current={view,adapter,makeState,attrs,config,imageViews};
    inputRef.current=adapter;
    if(config.snapshot?.focus){
      view.dispatch(view.state.tr.setSelection(Selection.atEnd(view.state.doc)));
      view.focus();
    }
    notify();
    return()=>{if(inputRef.current===adapter)inputRef.current=null;instance.current=null;view.destroy();};
    // Initial value belongs to this editor instance. Controlled updates below
    // are equality-checked, not document recreation after every transaction.
  },[inputRef]);
  useLayoutEffect(()=>{
    const current=instance.current;
    if(!current)return;
    const {view,makeState,attrs,imageViews}=current;
    const attachmentsChanged=current.config.attachments!==attachments;
    current.config={draft,placeholder,disabled,ariaProps,snapshot,attachments};
    if(draft?.rich_content){
      const target=schema.nodeFromJSON(richToPM(draft.rich_content));
      if(!target.eq(view.state.doc)&&!view.composing){view.updateState(makeState(draft.rich_content));setImage(null);}
    }
    view.setProps({editable:()=>!current.config.disabled,attributes:attrs(current.config)});
    if(attachmentsChanged)for(const render of imageViews)render();
  },[draft,placeholder,disabled,ariaProps,snapshot,attachments]);
  function closeLink(){
    setDialog(null);setLinkError('');
    instance.current?.view.focus();
  }
  function submitLink(event,remove=false){
    event.preventDefault();
    const current=instance.current;
    if(!current||current.config.disabled||current.view.composing||!sameBookmark(current.view,dialog)){closeLink();return;}
    const href=remove?null:safeRichHref(dialog.href);
    if(!remove&&(!href||!dialog.label.trim()||/\p{Cc}|[\uD800-\uDFFF]/u.test(dialog.title))){setLinkError(tr('Введите безопасную ссылку и текст'));return;}
    const {view}=current,{start,end}=dialog;
    let trn=view.state.tr.setSelection(TextSelection.create(view.state.doc,start,end));
    if(remove)trn.removeMark(start,end,schema.marks.link);
    else{
      let finish=end;
      if(dialog.label!==dialog.text){
        // Replacing label text is explicit; retain styles at the old start.
        const marks=view.state.doc.resolve(start).marks().filter(mark=>mark.type!==schema.marks.link&&mark.type!==schema.marks.code);
        trn=trn.replaceWith(start,end,schema.text(dialog.label,marks));
        finish=start+dialog.label.length;
      }
      const mark=schema.marks.link.create({href,title:dialog.title||null});
      trn.removeMark(start,finish,schema.marks.link).addMark(start,finish,mark);
    }
    view.dispatch(closeHistory(trn));closeLink();
  }
  return <div className={styles.richComposerShell}>
    <div ref={host} className={styles.richComposer} data-rich-composer=""/>
    {image&&<section className={styles.imageControls} aria-label={tr('Изображение')} onKeyDown={event=>event.stopPropagation()}>
      <label>{tr('Размер')}<select aria-label={tr('Размер')} value={image.size} disabled={disabled} onChange={event=>instance.current?.adapter.editRichImage(image.attachment_id,{size:event.target.value})}>
        {['s','m','l','full'].map(size=><option key={size} value={size}>{size}</option>)}
      </select></label>
      <label>{tr('Выравнивание')}<select aria-label={tr('Выравнивание')} value={image.align} disabled={disabled} onChange={event=>instance.current?.adapter.editRichImage(image.attachment_id,{align:event.target.value})}>
        <option value="left">{tr('Слева')}</option><option value="center">{tr('По центру')}</option><option value="right">{tr('Справа')}</option>
      </select></label>
      <label>{tr('Описание')}<input aria-label={tr('Описание')} maxLength={256} value={image.alt??''} disabled={disabled} onChange={event=>instance.current?.adapter.editRichImage(image.attachment_id,{alt:event.target.value})}/></label>
      <label>{tr('Подпись')}<textarea aria-label={tr('Подпись')} rows={2} maxLength={1024} value={image.caption??''} disabled={disabled} onChange={event=>instance.current?.adapter.editRichImage(image.attachment_id,{caption:event.target.value})}/></label>
      <button type="button" disabled={disabled} aria-label={tr('Выше')} onClick={()=>instance.current?.adapter.moveRichImage(image.attachment_id,-1)}>↑</button>
      <button type="button" disabled={disabled} aria-label={tr('Ниже')} onClick={()=>instance.current?.adapter.moveRichImage(image.attachment_id,1)}>↓</button>
      <button type="button" disabled={disabled} onClick={()=>instance.current?.adapter.removeRichImage(image.attachment_id)}>{tr('Убрать из текста')}</button>
    </section>}
    {dialog&&<div className={styles.dialogBackdrop}>
      <section role="dialog" aria-modal="true" aria-label={tr('Ссылка')} className={styles.dialog}
        onKeyDown={event=>{
          event.stopPropagation();
          if(event.key==='Escape'){event.preventDefault();closeLink();}
          else if(event.key==='Enter'){event.preventDefault();submitLink(event);}
          else if(event.key==='Tab'){
            const controls=[...event.currentTarget.querySelectorAll('input,button')];
            const index=controls.indexOf(document.activeElement);
            if(event.shiftKey&&index===0){event.preventDefault();controls.at(-1)?.focus();}
            else if(!event.shiftKey&&index===controls.length-1){event.preventDefault();controls[0]?.focus();}
          }
        }}>
        <strong>{tr('Ссылка')}</strong>
        <label>{tr('Текст ссылки')}<input value={dialog.label} onChange={event=>setDialog(v=>({...v,label:event.target.value}))}/></label>
        <label>{tr('Адрес ссылки')}<input autoFocus value={dialog.href} onChange={event=>setDialog(v=>({...v,href:event.target.value}))}/></label>
        <label>{tr('Заголовок ссылки')}<input maxLength={256} value={dialog.title} onChange={event=>setDialog(v=>({...v,title:event.target.value}))}/></label>
        {linkError&&<p role="alert">{linkError}</p>}
        <div className={styles.dialogActions}>
          <button type="button" onClick={closeLink}>{tr('Отмена')}</button>
          {dialog.existing&&<button type="button" onClick={event=>submitLink(event,true)}>{tr('Удалить ссылку')}</button>}
          <button type="button" onClick={submitLink}>{tr('Сохранить')}</button>
        </div>
      </section>
    </div>}
  </div>;
}
