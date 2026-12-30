// Validation-only scanner: mirrors the shared conservative visible-token
// grammar. It never grants mention identity or renders an occurrence.
const mentionPattern=/(?<![\p{L}\p{N}_.+\-/@\\#%=?!&])@(?:\{([^{}\r\n]{1,64})\}|([\p{L}\p{N}_](?:[\p{L}\p{N}_.-]{0,62}[\p{L}\p{N}_])?))(?![\p{L}\p{N}_@/-]|\.[\p{L}\p{N}_])/gu;
const urlPattern=/(?:(?<![\p{L}\p{N}_])[a-z][a-z0-9+.-]{0,30}:\/\/|(?<![\p{L}\p{N}_])www\.|(?<![\p{L}\p{N}_])mailto:|\/\/)[^\p{White_Space}<>"`]+/giu;
function visualContinuation(char){return Boolean(char&&/[\p{Cf}\p{M}]/u.test(char));}
function chunks(document){
  return document.blocks.flatMap(block=>block.type==='paragraph'?[block.runs]:
    ['code_block','image'].includes(block.type)?[]:block.items.map(item=>item.runs));
}
export function eligibleRichMentionCount(document,max=256){
  let count=0;
  for(const runs of chunks(document)){
    let text='';
    const excluded=[];
    for(const run of runs){
      const start=text.length;text+=run.text;
      if(run.marks.some(mark=>mark.type==='code'||mark.type==='link'))excluded.push({start,end:text.length});
    }
    for(const match of text.matchAll(urlPattern))excluded.push({start:match.index,end:match.index+match[0].length});
    excluded.sort((a,b)=>a.start-b.start||a.end-b.end);
    const merged=[];
    for(const range of excluded){
      if(merged.length&&range.start<=merged.at(-1).end)merged.at(-1).end=Math.max(merged.at(-1).end,range.end);
      else merged.push(range);
    }
    let cursor=0;
    for(const match of text.matchAll(mentionPattern)){
      const start=match.index,end=start+match[0].length;
      while(merged[cursor]?.end<=start)cursor++;
      if(merged[cursor]?.start<end)continue;
      if(match[2]!=null){
        const prev=start>0?String.fromCodePoint(text.codePointAt(start-(start>=2&&/[\uDC00-\uDFFF]/.test(text[start-1])?2:1))):'';
        const next=end<text.length?String.fromCodePoint(text.codePointAt(end)):'';
        if(visualContinuation(prev)||visualContinuation(next))continue;
      }
      if(++count>max)return count;
    }
  }
  return count;
}
