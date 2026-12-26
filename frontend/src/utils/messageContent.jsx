import { Fragment } from 'react';
import { inlineTokens, messageBlocks, splitCodeBlocks } from './messageMarkup';
import styles from './messageContent.module.css';

export { splitCodeBlocks };

export function highlightMatches(text, query, selected) {
  if (!query || !text.toLowerCase().includes(query)) return text;
  const escaped = query.replace(/[.*+?^${}()|[\]\\]/g, '\\$&');
  return text.split(new RegExp('(' + escaped + ')', 'gi')).map((part, index) =>
    index % 2 ? <mark key={index} data-selected={selected}>{part}</mark> : part
  );
}

export function formatMessageContent(text, customEmojis = [], options = {}) {
  if (!text) return '';

  const { emoji: emojiClassName, query, selected, mentions, mention: mentionClassName, preview } = options;
  const highlight = chunk => highlightMatches(chunk, query, selected);
  const mentioned = new Set((mentions || []).map(item => item.username));
  function highlightMentions(chunk, key) {
    if (!mentioned.size) return highlight(chunk);
    const pattern = /(?<![\p{L}\p{N}_.+\-/@])@(?:\{([^{}\r\n]{1,64})\}|([\p{L}\p{N}_](?:[\p{L}\p{N}_.-]{0,62}[\p{L}\p{N}_])?))(?![\p{L}\p{N}_-]|\.[\p{L}\p{N}_])/gu;
    const pieces = [];
    let last = 0;
    for (const match of chunk.matchAll(pattern)) {
      if (!mentioned.has(match[1] ?? match[2])) continue;
      pieces.push(highlight(chunk.slice(last,match.index)));
      pieces.push(<span key={`${key}-mention-${match.index}`} className={mentionClassName} data-mention={match[1] ?? match[2]}>{highlight(match[0])}</span>);
      last = match.index + match[0].length;
    }
    pieces.push(highlight(chunk.slice(last)));
    return pieces;
  }

  function plain(chunk) {
    return chunk.split(/(:[a-zA-Z0-9_]+:)/g).map((part, index) => {
      const emoji = index % 2 && customEmojis.find(item => item.shortcode === part.slice(1, -1));
      return emoji
        ? <img key={index} src={emoji.url} className={emojiClassName} alt={part} title={part} />
        : highlightMentions(part, index);
    });
  }

  // A label can contain style markers, but never a nested anchor, mention or
  // custom emoji. All label text is rendered through React, not HTML.
  function renderLabel(token,key) {
    if(typeof token==='string') return highlight(token);
    if(token.type==='literal' || token.type==='link') return highlight(token.text);
    if(token.type==='code') return <code key={key} className={styles.inlineCode}>{highlight(token.text)}</code>;
    const Tag=token.type;
    return <Tag key={key}>{token.children.map(renderLabel)}</Tag>;
  }
  function renderToken(token, key) {
    if (typeof token === 'string') return plain(token);
    if (token.type === 'literal') return highlight(token.text);
    if (token.type === 'code') return <code key={key} className={styles.inlineCode}>{highlight(token.text)}</code>;
    if (token.type === 'link') {
      const matchUrl = query && token.href.toLowerCase().includes(query) && !token.text.toLowerCase().includes(query);
      const label = inlineTokens(token.text).map(renderLabel);
      return <a key={key} href={token.href} title={token.title || token.href} target="_blank" rel="noopener noreferrer"
        className={styles.link} onClick={event => event.stopPropagation()}>
        {matchUrl ? <mark data-selected={selected}>{label}</mark> : label}
      </a>;
    }
    const Tag = token.type;
    return <Tag key={key}>{token.children.map(renderToken)}</Tag>;
  }

  const inline = line => inlineTokens(line).map(renderToken);
  if (preview) {
    return splitCodeBlocks(text).map(part => part.type === 'code' ? highlight(part.content) : inline(part.content));
  }
  const blocks = messageBlocks(text);
  return blocks.map(({ type: List, lines, start }, key) => {
    if (List === 'text') return lines.map((line, index) => {
      const blankBeforeList = !line && index === lines.length - 1 && key < blocks.length - 1;
      return <Fragment key={index}>{index !== 0 && '\n'}{blankBeforeList ? <br /> : inline(line)}</Fragment>;
    });
    return <List key={key} start={start} className={styles.list}>
      {lines.map((line, index) => <li key={index}>{inline(line)}</li>)}
    </List>;
  });
}
