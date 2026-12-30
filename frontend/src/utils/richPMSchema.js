import { safeRichHref } from './richContent.js';

// Factory keeps the dependency out of the read-side graph. The lazy rich
// editor injects the pinned prosemirror-model Schema constructor.
export function createRichSchema(Schema) {
  return new Schema({
    nodes:{
      doc:{content:'block+'},
      paragraph:{content:'text*',group:'block',whitespace:'pre',parseDOM:[{tag:'p',preserveWhitespace:'full'}],toDOM:()=>['p',0]},
      bullet_list:{content:'list_item+',group:'block',parseDOM:[{tag:'ul'}],toDOM:()=>['ul',0]},
      ordered_list:{attrs:{start:{default:1,validate:value=>{
        if(!Number.isInteger(value)||value<1||value>999999999)throw new RangeError('Invalid list start');
      }}},content:'list_item+',group:'block',parseDOM:[{tag:'ol',getAttrs:dom=>{
        const start=Number(dom.getAttribute('start')||1);
        return Number.isInteger(start)&&start>=1&&start<=999999999?{start}:false;
      }}],toDOM:node=>['ol',{start:node.attrs.start},0]},
      // PM's wrapInList builds a temporary multi-paragraph item before splitting.
      // Wire conversion rejects any final item containing other than one paragraph.
      list_item:{content:'paragraph+',parseDOM:[{tag:'li'}],toDOM:()=>['li',0]},
      code_block:{attrs:{language:{default:null,validate:value=>{
        if(value!==null&&(typeof value!=='string'||!/^[a-z0-9_+-]{1,32}$/.test(value)))throw new RangeError('Invalid code language');
      }}},content:'text*',group:'block',marks:'',code:true,defining:true,
        parseDOM:[{tag:'pre',preserveWhitespace:'full',getAttrs:dom=>{
          const language=dom.getAttribute('data-rich-language');
          return language===null||/^[a-z0-9_+-]{1,32}$/.test(language)?{language}:false;
        }}],
        toDOM:node=>['pre',node.attrs.language?{'data-rich-language':node.attrs.language}:{},['code',0]]},
      // A detached, inert atom; external HTML is never allowed to create one.
      image:{group:'block',atom:true,selectable:true,isolating:true,attrs:{
        attachment_id:{validate:value=>{if(!Number.isInteger(value)||value<1||value>2147483647)throw new RangeError('Invalid attachment ID');}},
        size:{default:'m',validate:value=>{if(!['s','m','l','full'].includes(value))throw new RangeError('Invalid image size');}},
        align:{default:'center',validate:value=>{if(!['left','center','right'].includes(value))throw new RangeError('Invalid image alignment');}},
        alt:{default:null},caption:{default:null},
      },leafText:node=>'[Image]'+(node.attrs.caption?' '+node.attrs.caption:''),
        toDOM:node=>['figure',{'data-rich-image':String(node.attrs.attachment_id),'data-size':node.attrs.size,'data-align':node.attrs.align,
          contenteditable:'false'},['span','📷 #'+node.attrs.attachment_id],...(node.attrs.caption!==null?[['figcaption',node.attrs.caption]]:[])]},
      text:{group:'inline'},
    },
    // Schema order equals wire canonical mark order. Code can combine with
    // styles, unlike StarterKit default. Link and code are mutually exclusive.
    marks:{
      bold:{parseDOM:[{tag:'strong'},{tag:'b'}],toDOM:()=>['strong',0]},
      italic:{parseDOM:[{tag:'em'},{tag:'i'}],toDOM:()=>['em',0]},
      strike:{parseDOM:[{tag:'del'},{tag:'s'},{tag:'strike'}],toDOM:()=>['del',0]},
      code:{excludes:'code link',parseDOM:[{tag:'code'}],toDOM:()=>['code',0]},
      link:{attrs:{href:{validate:value=>{if(!safeRichHref(value))throw new RangeError('Invalid link');}},
        title:{default:null,validate:value=>{
          if(value!==null&&(typeof value!=='string'||Array.from(value).length>256||/\p{Cc}|[\uD800-\uDFFF]/u.test(value)))throw new RangeError('Invalid link title');
        }}},excludes:'link code',inclusive:false,
        parseDOM:[{tag:'a[href]',getAttrs:dom=>{
          const href=safeRichHref(dom.getAttribute('href'));
          if(!href)return false;
          const title=dom.getAttribute('data-rich-link-title');
          if(title!==null&&(Array.from(title).length>256||/\p{Cc}|[\uD800-\uDFFF]/u.test(title)))return false;
          return {href,title};
        }}],toDOM:mark=>{
          const href=safeRichHref(mark.attrs.href);
          return href?['a',{href,title:mark.attrs.title?mark.attrs.title+'\n'+href:href,
            ...(mark.attrs.title===null?{}:{'data-rich-link-title':mark.attrs.title}),rel:'noopener noreferrer'},0]:['span',0];
        }},
    },
  });
}
