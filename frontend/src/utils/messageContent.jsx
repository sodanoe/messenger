// Утилиты для рендера текста сообщения: эмодзи-шорткоды, ссылки, ```код```-блоки.

// Ссылки вида http(s)://... или www....
const URL_REGEX = /((?:https?:\/\/|www\.)[^\s<]+)/gi;

// Хвостовая пунктуация, которую не включаем в ссылку (типа "зайди на ya.ru.")
const TRAILING_PUNCTUATION = /[.,!?:;'"]+$/;

export function highlightMatches(text, query, selected) {
  if (!query || !text.toLowerCase().includes(query)) return text;
  const escaped = query.replace(/[.*+?^${}()|[\]\\]/g, '\\$&');
  return text.split(new RegExp('(' + escaped + ')', 'gi')).map((part, index) =>
    index % 2 ? <mark key={index} data-selected={selected}>{part}</mark> : part
  );
}

/**
 * Превращает текст сообщения в массив строк/React-элементов:
 * - :shortcode: заменяется на кастомный эмодзи (img), если он есть в customEmojis
 * - URL (http(s):// или www.) превращается в кликабельную ссылку
 *
 * @param {string} text
 * @param {Array<{shortcode: string, url: string}>} customEmojis
 * @param {{ emoji?: string, link?: string }} classNames - css-классы для img/a
 * @returns {Array<string|JSX.Element>}
 */
export function formatMessageContent(text, customEmojis = [], classNames = {}) {
  if (!text) return '';

  const { emoji: emojiClassName, link: linkClassName, query, selected, mentions, mention: mentionClassName } = classNames;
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

  // Сначала разбиваем по кастомным эмодзи :shortcode:
  const emojiParts = text.split(/(:[a-zA-Z0-9_]+:)/g);

  const result = [];

  emojiParts.forEach((part, pi) => {
    if (part.startsWith(':') && part.endsWith(':')) {
      const shortcode = part.slice(1, -1);
      const emoji = customEmojis.find((e) => e.shortcode === shortcode);

      if (emoji) {
        result.push(
          <img
            key={`emoji-${pi}`}
            src={emoji.url}
            className={emojiClassName}
            alt={part}
            title={part}
          />
        );
        return;
      }
    }

    // В обычном тексте ищем ссылки
    const linkParts = part.split(URL_REGEX);

    linkParts.forEach((chunk, ci) => {
      if (!chunk) return;

      // При split с захватывающей группой нечётные индексы — это совпадения URL_REGEX
      if (ci % 2 === 1) {
        let url = chunk;
        let trailing = '';

        const match = url.match(TRAILING_PUNCTUATION);
        if (match) {
          trailing = match[0];
          url = url.slice(0, -trailing.length);
        }

        const href = /^https?:\/\//i.test(url) ? url : `https://${url}`;

        result.push(
          <a
            key={`link-${pi}-${ci}`}
            href={href}
            target="_blank"
            rel="noopener noreferrer"
            className={linkClassName}
            onClick={(e) => e.stopPropagation()}
          >
            {highlight(url)}
          </a>
        );

        if (trailing) result.push(highlight(trailing));
      } else {
        result.push(highlightMentions(chunk, `${pi}-${ci}`));
      }
    });
  });

  return result;
}

// ```lang\n...код...\n```  (lang опционален)
const CODE_BLOCK_REGEX = /```(\w*)\n?([\s\S]*?)```/g;

/**
 * Разбивает текст сообщения на сегменты:
 * { type: 'text', content } — обычный текст (дальше через formatMessageContent)
 * { type: 'code', lang, content } — содержимое ```fenced``` блока
 *
 * @param {string} text
 * @returns {Array<{type: 'text'|'code', content: string, lang?: string}>}
 */
export function splitCodeBlocks(text) {
  if (!text) return [];

  const segments = [];
  let lastIndex = 0;
  let match;

  CODE_BLOCK_REGEX.lastIndex = 0;
  while ((match = CODE_BLOCK_REGEX.exec(text)) !== null) {
    if (match.index > lastIndex) {
      segments.push({ type: 'text', content: text.slice(lastIndex, match.index) });
    }
    segments.push({
      type: 'code',
      lang: (match[1] || '').toLowerCase(),
      content: match[2].replace(/\n$/, ''),
    });
    lastIndex = match.index + match[0].length;
  }

  if (lastIndex < text.length) {
    segments.push({ type: 'text', content: text.slice(lastIndex) });
  }

  return segments;
}