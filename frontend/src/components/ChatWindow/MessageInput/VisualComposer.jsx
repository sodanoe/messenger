import { useLayoutEffect, useRef } from 'react';
import { Annotation, Compartment, EditorState, Transaction } from '@codemirror/state';
import { Decoration, EditorView, ViewPlugin, keymap, placeholder as editorPlaceholder } from '@codemirror/view';
import { history, historyKeymap, defaultKeymap, isolateHistory, redo } from '@codemirror/commands';
import { visualMarkdownRanges } from '../../../utils/messageMarkup';
import { singleChange } from '../../../utils/composerInput';
import styles from './VisualComposer.module.css';

// A visual projection of Markdown, not an HTML editor. No parser or adapter
// serializes DOM to storage. Native selection, clipboard, history and IME
// belong to CodeMirror. Markdown syntax is exposed when the selection enters
// a hidden source range (e.g. the link address selected by the toolbar).
const markClasses={strong:'cm-strong',em:'cm-em',del:'cm-del',code:'cm-code',link:'cm-link',block:'cm-block',listMarker:'cm-listMarker'};
const shadowEdit=Annotation.define();

function decorations(view) {
  const selection=view.state.selection.main;
  return Decoration.set(visualMarkdownRanges(view.state.doc.toString()).flatMap(({from,to,style,hide})=>{
    if(hide) {
      // Avoid covering a caret within syntax, or a range selected specifically
      // to edit the Markdown destination. A selection of the visible label
      // can keep the surrounding delimiters hidden.
      const enters=point=>point>from && point<to;
      if(enters(selection.from)||enters(selection.to)||
        (!selection.empty && selection.from>=from && selection.to<=to)) return [];
      return [Decoration.replace({}).range(from,to)];
    }
    return markClasses[style]?[Decoration.mark({class:markClasses[style]}).range(from,to)]:[];
  }),true);
}
const visualProjection=ViewPlugin.fromClass(class {
  constructor(view){this.decorations=decorations(view);}
  update(update){
    // Avoid reprojecting DOM under the user's native IME composition. Map
    // existing decorations across the composing edits, then refresh on commit.
    if(update.view.composing) this.decorations=this.decorations.map(update.changes);
    else if(update.docChanged||update.selectionSet||update.focusChanged||update.transactions.length)this.decorations=decorations(update.view);
  }
},{decorations:plugin=>plugin.decorations});

function selection(value,start,end=start) {
  const clamp=point=>Math.max(0,Math.min(point,value.length));
  return {anchor:clamp(start),head:clamp(end)};
}

export default function VisualComposer({inputRef,value,snapshot,placeholder,disabled,ariaProps,
  onInput,onKeyDown,onClick,onBlur}) {
  const host=useRef(null), instance=useRef(null), callbacks=useRef(null);
  useLayoutEffect(()=>{callbacks.current={onInput,onKeyDown,onClick,onBlur};});
  const options=useRef({value,snapshot,placeholder,disabled,ariaProps});
  useLayoutEffect(()=>{
    const initial=options.current;
    const editable=new Compartment(), attributes=new Compartment(), hint=new Compartment();
    const flags=flag=>[EditorState.readOnly.of(flag),EditorView.editable.of(!flag)];
    const attrs=(label,extra,flag)=>EditorView.contentAttributes.of({'aria-label':label,'aria-multiline':'true',
      'aria-disabled':String(flag),'spellcheck':'true',...extra});
    let view;
    const extensions=[
      EditorState.lineSeparator.of('\n'),EditorView.lineWrapping,history(),
      editable.of(flags(initial.disabled)),attributes.of(attrs(initial.placeholder,initial.ariaProps,initial.disabled)),
      hint.of(editorPlaceholder(initial.placeholder || '')),visualProjection,
      EditorView.domEventHandlers({
        keydown(event){
          if(event.isComposing || event.keyCode===229 || view.composing) return false;
          // Some mobile/desktop keyboards report a lowercase key even with
          // Shift held. Treat the physical redo shortcut unambiguously.
          if((event.ctrlKey||event.metaKey) && event.shiftKey && !event.altKey && event.key.toLowerCase()==='z') {
            event.preventDefault();redo(view);return true;
          }
          // These existing controllers own send, mentions, and formatting
          // shortcuts. CodeMirror handles all other editing keystrokes.
          callbacks.current.onKeyDown?.({key:event.key,ctrlKey:event.ctrlKey,metaKey:event.metaKey,
            shiftKey:event.shiftKey,altKey:event.altKey,nativeEvent:event,preventDefault:()=>event.preventDefault(),
            stopPropagation:()=>event.stopPropagation()});
          return event.defaultPrevented;
        },
        compositionend(){
          requestAnimationFrame(()=>{if(instance.current?.view===view&&!view.composing)view.dispatch({});});
          return false;
        },
        paste(event){return [...(event.clipboardData?.items || [])].some(item=>item.type.startsWith('image/'));},
        drop(event){return Boolean(event.dataTransfer?.files?.length);},
        click(){callbacks.current.onClick?.(adapter.value,adapter.selectionStart);return false;},
        blur(){callbacks.current.onBlur?.();return false;},
      }),
      keymap.of([...historyKeymap,...defaultKeymap]),
      EditorView.updateListener.of(update=>{
        if(update.docChanged && !update.transactions.some(t=>t.annotation(shadowEdit))) {
          callbacks.current.onInput?.(adapter.value,adapter.selectionStart);
        }
      }),
    ];
    function makeState(text,start=0,end=start) {
      return EditorState.create({doc:text,selection:selection(text,start,end),extensions});
    }
    const startValue=initial.value ?? initial.snapshot?.value ?? '';
    view=new EditorView({state:makeState(startValue,initial.snapshot?.start ?? 0,initial.snapshot?.end ?? 0),parent:host.current});
    const adapter={
      get value(){return view.state.doc.toString();},
      set value(next){
        if(next===this.value)return;
        // External replacements must not become undoable (sending an empty
        // composer or loading a different persisted draft must reset history).
        const old=this.selectionStart;
        view.setState(makeState(next,old));
        // Reinstall current, not initial, disabled/ARIA state.
        const config=instance.current?.config || initial;
        view.dispatch({effects:[editable.reconfigure(flags(config.disabled)),attributes.reconfigure(attrs(config.placeholder,config.ariaProps,config.disabled)),hint.reconfigure(editorPlaceholder(config.placeholder || ''))]});
      },
      get disabled(){return view.state.readOnly;},
      get selectionStart(){return view.state.selection.main.from;},
      get selectionEnd(){return view.state.selection.main.to;},
      setSelectionRange(start,end){view.dispatch({selection:selection(this.value,start,end)});},
      applyEdit(next,start,end){
        if(view.state.readOnly || view.composing)return;
        const changes=singleChange(this.value,next);
        view.dispatch({changes,selection:selection(next,start,end),
          annotations:[shadowEdit.of(true),Transaction.userEvent.of('input'),isolateHistory.of('full')]});
      },
      focus(){view.focus();},blur(){view.contentDOM.blur();},
      hasFocus(){return view.hasFocus;},isComposing(){return view.composing;},
      visual:true,
    };
    instance.current={view,adapter,editable,attributes,hint,flags,attrs,config:initial};
    inputRef.current=adapter;
    if(initial.snapshot?.focus)view.focus();
    return ()=>{
      if(inputRef.current===adapter)inputRef.current=null;
      instance.current=null;view.destroy();
    };
  },[inputRef]);
  useLayoutEffect(()=>{
    const current=instance.current;
    if(!current)return;
    const {view,adapter,editable,attributes,hint,flags,attrs}=current;
    const previous=current.config;
    current.config={placeholder,disabled,ariaProps};
    if(value!==undefined && adapter.value!==value){adapter.value=value;return;}
    const effects=[];
    if(previous.disabled!==disabled)effects.push(editable.reconfigure(flags(disabled)));
    if(previous.placeholder!==placeholder)effects.push(hint.reconfigure(editorPlaceholder(placeholder || '')));
    const changedAria=Object.keys({...previous.ariaProps,...ariaProps}).some(key=>previous.ariaProps?.[key]!==ariaProps?.[key]);
    if(previous.disabled!==disabled||previous.placeholder!==placeholder||changedAria)effects.push(attributes.reconfigure(attrs(placeholder,ariaProps,disabled)));
    if(effects.length)view.dispatch({effects});
  },[value,disabled,placeholder,ariaProps]);
  return <div ref={host} className={styles.visual} data-visual-composer="" />;
}
