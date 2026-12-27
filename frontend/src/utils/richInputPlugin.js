import { Plugin, TextSelection } from 'prosemirror-state';
import { closeHistory, isHistoryTransaction, undo } from 'prosemirror-history';
import { pmToRich } from './richProseMirror.js';
import { blockShortcut, inlineShortcut, MAX_INPUT_LINE } from './richInputRules.js';

const protectedMark = mark => mark.type.name === 'code' || mark.type.name === 'link';
const trigger = /[*_~`) ]$/;

function shortcut(state, typedStart) {
  const {schema, doc, selection:{$cursor:cursor}} = state;
  if (!cursor || cursor.parent.type !== schema.nodes.paragraph) return null;
  const {parent, parentOffset:end, pos} = cursor;
  const marks = cursor.nodeBefore?.marks || [];
  if (marks.some(protectedMark)) return null;
  // Mask literal islands for matching only. Keep the actual nodes and marks.
  const offset = Math.max(0, end - MAX_INPUT_LINE - 1);
  let text = '';
  parent.nodesBetween(offset,end,(node,at) => {
    const part = node.text.slice(Math.max(0,offset-at),end-at);
    text += node.marks.some(protectedMark) ? part.replace(/[^\n]/g,'x') : part;
  });
  const line = text.slice(text.lastIndexOf('\n')+1);
  if (line.length > MAX_INPUT_LINE) return null;
  const base = pos - line.length;
  const block = cursor.depth === 1 && typedStart <= base &&
    end === parent.content.size && blockShortcut(line);
  if (block) {
    const type = schema.nodes[block.type], code = type === schema.nodes.code_block;
    const replacement = code ? type.create(block.attrs) :
      type.create(block.attrs,schema.nodes.list_item.create(null,schema.nodes.paragraph.create()));
    // Shift+Enter in the composer is a literal LF inside the paragraph.
    const split = base > cursor.start();
    const nodes = split ? [parent.cut(0,base-cursor.start()-1),replacement] : replacement;
    const tr = state.tr.replaceWith(cursor.before(),cursor.after(),nodes);
    const caret = base + (split ? 1 : 0) + (code ? 0 : 2);
    return tr.setSelection(TextSelection.create(tr.doc,caret)).setStoredMarks(code ? [] : marks);
  }
  if (line.endsWith(' ') || /^[\p{L}\p{M}\p{N}_]/u.test(cursor.nodeAfter?.text || '')) return null;
  const rule = inlineShortcut(line);
  if (!rule || base + rule.start < typedStart) return null;
  const prefix = line.slice(0,rule.start);
  if (/(?:^|\s)(?:[a-z][a-z0-9+.-]*:\/\/|www\.|mailto:|\/\/)\S*$/iu.test(prefix) ||
      prefix.lastIndexOf('@{') > prefix.lastIndexOf('}')) return null;
  const from = base + rule.from, to = base + rule.to;
  if ((rule.type === 'code' || rule.type === 'link') &&
      (doc.rangeHasMark(from,pos,schema.marks.code) || doc.rangeHasMark(from,pos,schema.marks.link))) return null;
  return state.tr.addMark(from,to,schema.marks[rule.type].create(rule.attrs))
    .delete(to,pos).delete(base+rule.start,from).setStoredMarks(marks);
}

function convert(plugin, state) {
  const {start} = plugin.getState(state);
  // Schema validation (e.g. title) can reject mark creation itself. Both
  // the literal Undo target and the result must also fit the wire budget.
  // On failure leave normal insertion to RichComposer's limit handling.
  let tr;
  try {
    tr = shortcut(state,start);
    if (!tr) return null;
    pmToRich(state.doc);
    pmToRich(tr.doc);
  } catch { return null; }
  const boundary = {doc:tr.doc, selection:tr.selection, marks:tr.storedMarks};
  return closeHistory(tr.setMeta(plugin,{start, converted:true, boundary})).scrollIntoView();
}

function dispatchInput(plugin, view, tr) {
  const before = view.state;
  view.dispatch(tr);
  if (view.state !== before && plugin.getState(view.state)?.converted) {
    // Keep subsequent typing out of the conversion's history event.
    view.dispatch(closeHistory(view.state.tr));
  }
}

function revertShortcut(plugin,view,event) {
  if (event.defaultPrevented || event.isComposing || event.keyCode === 229 || !view.editable || view.composing ||
      !plugin.getState(view.state)?.converted) return false;
  return undo(view.state,view.dispatch);
}

// Install once per EditorState after history() and before the base keymap.
// Only handleTextInput establishes a typed span. A paste, external draft,
// selection change, programmatic insert or history step cannot supply openers.
export function richInputPlugin() {
  let timer, session = 0;
  const cancel = () => { clearTimeout(timer); session++; };
  return new Plugin({
    state:{
      init:() => null,
      apply(tr, previous) {
        const meta = tr.getMeta(this);
        if (meta) return {boundary:previous?.boundary, ...meta};
        if (!tr.docChanged && !tr.selectionSet && !tr.storedMarksSet) return previous;
        return previous?.boundary ? {boundary:previous.boundary} : null;
      },
    },
    appendTransaction(transactions, _old, state) {
      // RichComposer publishes only the final state, not the literal interim.
      const last = transactions.at(-1);
      if (last.getMeta(this)?.complete) return convert(this,state);
      // History restores selections but not stored marks. Don't let a
      // just-closed style leak into further typing after Undo/Redo.
      const boundary = this.getState(state)?.boundary;
      if (boundary && isHistoryTransaction(last) && boundary.selection.eq(state.selection) &&
          boundary.doc.eq(state.doc)) return state.tr.setStoredMarks(boundary.marks);
      return null;
    },
    props:{
      handleTextInput(view, from, to, text, deflt) {
        const {state} = view, cursor = state.selection.$cursor;
        if (!view.editable || !cursor || cursor.pos !== to || cursor.parent.type !== state.schema.nodes.paragraph) return false;
        const tr = deflt();
        const composing = view.composing;
        const previous = this.getState(state)?.start;
        if (!composing && !tr.getMeta('composition') && (from !== to || !/^.$/u.test(text))) return false;
        if (from !== to && (previous == null || from < previous)) return false;
        if (tr.selection.$cursor?.pos !== from + text.length || !tr.docChanged) return false;
        const start = previous ?? from;
        const matches = trigger.test(text);
        const pending = matches && composing ? {session, char:text.at(-1)} : null;
        dispatchInput(this,view,tr.setMeta(this,{start,complete:matches && !composing,pending}));
        return true;
      },
      handleKeyDown(view,event) {
        if (event.key !== 'Backspace' || event.ctrlKey || event.metaKey || event.altKey || event.shiftKey) return false;
        return revertShortcut(this,view,event);
      },
      handleDOMEvents:{
        // Some virtual keyboards send no usable keydown.
        beforeinput(view,event) {
          if (event.inputType !== 'deleteContentBackward' || !event.cancelable || !revertShortcut(this,view,event)) return false;
          event.preventDefault();
          return true;
        },
        compositionstart:cancel, blur:cancel,
        compositionend(view,event) {
          const {state} = view;
          const pending = this.getState(state)?.pending;
          const committed = pending?.session === session && event.data?.endsWith(pending.char);
          cancel();
          if (!committed) return false;
          // PM may still flush a final DOM mutation. Never apply a stale
          // conversion after cancellation, focus change, reset or new input.
          timer = setTimeout(() => {
            if (view.isDestroyed || view.composing || !view.editable || view.state !== state || !view.hasFocus()) return;
            const tr = convert(this,state);
            if (tr) dispatchInput(this,view,tr);
          },0);
          return false;
        },
      },
    },
    view:() => ({destroy:cancel}),
  });
}
