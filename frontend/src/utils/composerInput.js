// A small interface shared by the existing textarea and the visual Markdown
// view. All offsets are UTF-16 offsets into the original Markdown document.
const composingTextareas=new WeakSet();
// Previous versions persisted an empty paragraph after sending. It is not a
// pending message or a format choice. Keep empty *structured* drafts intact.
export function pendingRichDraft(draft) {
  const blocks=draft?.rich_content?.blocks;
  if(draft?.format==='rich-v1' && blocks?.length===1 && blocks[0].type==='paragraph' && blocks[0].runs?.length===0)return null;
  return draft;
}
export function setComposerComposing(input,active) {
  if(active)composingTextareas.add(input);
  else composingTextareas.delete(input);
}
export function isComposerComposing(input) {
  return Boolean(input && (input.isComposing?.()||composingTextareas.has(input)));
}

export function isComposerFocused(input) {
  return Boolean(input && (input.hasFocus ? input.hasFocus() : document.activeElement === input));
}

export function applyComposerEdit(input,value,start,end=start) {
  if(input.applyEdit) input.applyEdit(value,start,end);
  else {
    input.value=value;
    input.setSelectionRange(start,end);
  }
}

// A programmatic edit should preserve native undo when supported by the
// visual view. External value replacement (send, draft load) is separate.
export function singleChange(previous,next) {
  let from=0, oldEnd=previous.length, newEnd=next.length;
  while(from<oldEnd && from<newEnd && previous[from]===next[from]) from++;
  while(oldEnd>from && newEnd>from && previous[oldEnd-1]===next[newEnd-1]) {oldEnd--;newEnd--;}
  // Keep the entire code point in an edit even when two emoji share a high
  // surrogate. CM positions, like textarea offsets, are UTF-16.
  const insidePair=(text,point)=>point>0 && point<text.length &&
    /[\uD800-\uDBFF]/.test(text[point-1]) && /[\uDC00-\uDFFF]/.test(text[point]);
  if(insidePair(previous,from)||insidePair(next,from))from--;
  if(insidePair(previous,oldEnd)||insidePair(next,newEnd)){oldEnd++;newEnd++;}
  return {from,to:oldEnd,insert:next.slice(from,newEnd)};
}
