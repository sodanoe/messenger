import assert from 'node:assert/strict';
import test from 'node:test';
import { inlineTokens, messageBlocks, splitCodeBlocks } from '../../frontend/src/utils/messageMarkup.js';

test('Оформление не меняет имена, шорткоды, обычные подчёркивания и незакрытые маркеры', () => {
  assert.deepEqual(inlineTokens('**@user_name _мир_ :wave:** *да* ~~нет~~'), [
    { type: 'strong', children: ['@user_name ', { type: 'em', children: ['мир'] }, ' :wave:'] },
    ' ', { type: 'em', children: ['да'] }, ' ', { type: 'del', children: ['нет'] },
  ]);
  const text = 'file_one_two @_name_ @{user *one*} :_wave_: 🙂 2 * 3 **** ~~~~ **открыто';
  assert.equal(inlineTokens(text).join(''), text);
});

test('Код остаётся буквальным, язык распознаётся только перед переносом', () => {
  const text = '**@name** :wave: [x](https://example.test) <div>';
  assert.deepEqual(inlineTokens('`' + text + '`'), [{ type: 'code', text }]);
  assert.deepEqual(splitCodeBlocks('до```JS\r\n' + text + '\r\n```после```hello world```'), [
    { type: 'text', content: 'до' }, { type: 'code', lang: 'js', content: text },
    { type: 'text', content: 'после' }, { type: 'code', lang: '', content: 'hello world' },
  ]);
});

test('Группы списков сохраняют порядок, номер начала и пустые строки', () => {
  const blocks = messageBlocks('до\r\n\r\n- один\n* **два**\n4. три\n5) четыре\nпосле\n  текст');
  assert.deepEqual(blocks.map(block => block.type), ['text', 'ul', 'ol', 'text']);
  assert.deepEqual(blocks.map(block => block.lines), [['до', ''], ['один', '**два**'], ['три', 'четыре'], ['после', '  текст']]);
  assert.equal(blocks[2].start, 4);
});

test('Адреса, скобки и пунктуация не конфликтуют с разметкой', () => {
  const links = inlineTokens('[сайт](https://example.test/a_(b)) www.example.test, HTTP://example.test. [почта](mailto:a@example.test)');
  assert.deepEqual(links.filter(token => token.href).map(token => token.href), [
    'https://example.test/a_(b)', 'https://www.example.test/', 'http://example.test/', 'mailto:a@example.test',
  ]);
  assert.deepEqual(inlineTokens('**https://example.test/path**!'), [
    { type: 'strong', children: [{ type: 'link', text: 'https://example.test/path', href: 'https://example.test/path' }] }, '!',
  ]);
});

test('Недопустимые ссылки и изображения остаются текстом', () => {
  for (const target of ['javascript:alert(1)', 'JaVaScRiPt:1', 'java\tscript:1', 'data:text/html,<svg onload=alert(1)>',
    'vbscript:1', 'file:///etc/hosts', '//example.test', '/relative', 'https://', 'https:///bad', 'https://user@example.test',
    'https://bad\\host', 'https://bad\u0000host', 'https://bad"onclick="x', 'mailto:x%0d%0abcc:y', 'ftp://example.test']) {
    const text = `[x](${target})`;
    assert.deepEqual(inlineTokens(text), [{ type: 'literal', text }]);
  }
  const image = '![alt](https://example.test/pixel.png)';
  assert.deepEqual(inlineTokens(image), [{ type: 'literal', text: image }]);
  assert.deepEqual(inlineTokens('<script>alert(1)</script>'), ['<script>alert(1)</script>']);
  const tag = '<img src="https://example.test/x" onerror="alert(1)">';
  assert.deepEqual(inlineTokens(tag), [{ type: 'literal', text: tag }]);
});

test('Unclosed code retains literal content without promoting contained markup', () => {
  assert.deepEqual(inlineTokens('prefix `**@name** https://example.test'), [
    'prefix ', {type:'literal',text:'`**@name** https://example.test'},
  ]);
  assert.deepEqual(splitCodeBlocks('before```js\n@name **bold**'), [
    {type:'text',content:'before'}, {type:'code',lang:'js',content:'@name **bold**'},
  ]);
});

test('Maximum-length malformed markup remains bounded and literal', () => {
  for (const fragment of ['[a](', '<a ', '**a', 'https://x.', '[' ]) {
    const text=fragment.repeat(Math.ceil(32768/fragment.length)).slice(0,32768);
    assert.ok(inlineTokens(text).length <= text.length);
  }
});

test('adjacent markers and links render in all six orders with title separate from safe href',()=>{
  const orders=[['**','_','~~'],['**','~~','_'],['_','**','~~'],['_','~~','**'],['~~','_','**'],['~~','**','_']];
  const tags={'**':'strong','_':'em','~~':'del'};
  for(const order of orders){
    for(const body of ['текст','https://example.test/a','[ссылка](https://ya.ru/ "https://ya.ru/")']){
      const text=order.join('')+body+[...order].reverse().join('');
      let token=inlineTokens(text)[0];
      for(const marker of order){assert.equal(token.type,tags[marker],text);token=token.children[0];}
      if(body==='текст') assert.equal(token,body);
      else if(body.startsWith('http')) assert.equal(token.href,body);
      else assert.deepEqual(token,{type:'link',text:'ссылка',href:'https://ya.ru/',title:'https://ya.ru/'});
    }
  }
  assert.deepEqual(inlineTokens('_~~а просто курсив~~_'),[{type:'em',children:[{type:'del',children:['а просто курсив']}]}]);
  for(const target of ['javascript:evil "title"','https://user@example.test "title"','https://example.test "bad" extra']){
    const source='[link]('+target+')';
    assert.deepEqual(inlineTokens(source),[{type:'literal',text:source}]);
  }
});
