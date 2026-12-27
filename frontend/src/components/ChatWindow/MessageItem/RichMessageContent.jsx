import { Fragment } from 'react';
import { safeRichHref } from '../../../utils/richContent';
import { richMessageRenderPlan } from '../../../utils/richRenderPlan';
import CodeBlock from './CodeBlock/CodeBlock';
import styles from './RichMessageContent.module.css';

function Segment({segment,emojiClass,mentionClass,selected}){
  let body=segment.emojiUrl
    ? <img src={segment.emojiUrl} alt={segment.text} title={segment.text} className={emojiClass}/>
    : segment.text;
  if(segment.highlight)body=<mark data-selected={selected}>{body}</mark>;
  if(segment.mention)body=<span data-mention={segment.mention} className={mentionClass}>{body}</span>;
  for(const mark of [...segment.marks].reverse()){
    if(mark.type==='bold')body=<strong>{body}</strong>;
    else if(mark.type==='italic')body=<em>{body}</em>;
    else if(mark.type==='strike')body=<del>{body}</del>;
    else if(mark.type==='code')body=<code className={styles.inlineCode}>{body}</code>;

  }
  return body;
}
/** Only call for a rich-v1/unknown-format message; never parse projection as Markdown. */
export default function RichMessageContent({message,query,selected,customEmojis,emojiClass,mentionClass}){
  const blocks=richMessageRenderPlan(message,{query,customEmojis});
  if(!blocks)return <span className={styles.literal}>{typeof message?.content==='string'?message.content:''}</span>;
  const segments=pieces=>{
    const groups=[];
    for(const segment of pieces){
      const link=segment.marks.find(mark=>mark.type==='link');
      const prior=groups.at(-1);
      if(link&&prior?.link?.href===link.href&&prior.link.title===link.title)prior.pieces.push(segment);
      else groups.push({link,pieces:[segment]});
    }
    return groups.map(({link,pieces},index)=>{
      const body=pieces.map((segment,i)=><Segment key={i} {...{segment,emojiClass,mentionClass,selected}}/>);
      const href=link&&safeRichHref(link.href);
      return href?<a key={index} href={href} title={link.title?link.title+'\n'+href:href} target="_blank"
        rel="noopener noreferrer" className={styles.link} onClick={event=>event.stopPropagation()}>{body}</a>:<Fragment key={index}>{body}</Fragment>;
    });
  };
  return <div className={styles.rich} data-rich-content="">
    {blocks.map((block,index)=><Fragment key={index}>
      {block.type==='paragraph'?<p>{block.segments.length?segments(block.segments):<br/>}</p>:
       block.type==='code_block'?<CodeBlock lang={block.language} code={block.text} query={query} selected={selected}/>:
       block.type==='ordered_list'?<ol start={block.start}>{block.items.map((item,i)=><li key={i}>{item.length?segments(item):<br/>}</li>)}</ol>:
       <ul>{block.items.map((item,i)=><li key={i}>{item.length?segments(item):<br/>}</li>)}</ul>}
    </Fragment>)}
  </div>;
}
