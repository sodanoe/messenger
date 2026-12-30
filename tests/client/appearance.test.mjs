import { test } from 'node:test';
import assert from 'node:assert/strict';
import { ACCENTS, DEFAULT_ACCENT, readAppearance, accentTokens, contrastRatio, mixColor, applyAppearance } from '../../frontend/src/utils/appearance.js';
function memory() {const data=new Map();return {getItem:k=>data.get(k)??null,setItem:(k,v)=>data.set(k,String(v)),removeItem:k=>data.delete(k)};}

test('all accent pairs meet 4.5:1 on neutral, tinted and accent-filled surfaces',()=>{
  assert.equal(Object.keys(ACCENTS).length,8);
  for(const key of Object.keys(ACCENTS)) for(const mode of ['light','dark']){
    const dark=mode==='dark', bg=dark?'#111111':'#FFFFFF', panel=dark?'#1A1A1A':'#F0F4F8';
    const text=dark?'#FFFFFF':'#1B3550', secondary=dark?'#AEBCCD':'#334B65';
    const t=accentTokens(key,mode), sidebar=mixColor(bg,t.color,.1), raised=mixColor(panel,t.color,.10), selected=mixColor(raised,t.color,.10);
    for(const surface of [bg,panel,sidebar,raised,selected]) for(const foreground of [text,secondary,t.color]){
      assert.ok(contrastRatio(surface,foreground)>=4.5,`${key}/${mode} ${surface}/${foreground}: ${contrastRatio(surface,foreground)}`);
    }
    assert.ok(contrastRatio(t.on,t.color)>=4.5);
    assert.ok(contrastRatio(t.on,t.hover)>=4.5);
    assert.ok(contrastRatio(text,selected)>=4.5);
  }
});
test('theme and accent migrate independently and invalid values fall back',()=>{
  const storage=memory();assert.deepEqual(readAppearance(storage),{theme:'system',accent:DEFAULT_ACCENT});
  storage.setItem('theme','purple');assert.deepEqual(readAppearance(storage),{theme:'dark',accent:'fuji'});
  storage.setItem('messenger:accent','sakura');storage.setItem('theme','light');assert.deepEqual(readAppearance(storage),{theme:'light',accent:'sakura'});
  storage.setItem('theme','__proto__');storage.setItem('messenger:accent','__proto__');assert.deepEqual(readAppearance(storage),{theme:'system',accent:DEFAULT_ACCENT});
  const dom=new Map(),vars=new Map();const doc={documentElement:{setAttribute:(k,v)=>dom.set(k,v),removeAttribute:k=>dom.delete(k),style:{setProperty:(k,v)=>vars.set(k,v)}}};
  const win={localStorage:storage,matchMedia:()=>({matches:true})};
  applyAppearance({theme:'system',accent:'matcha'},win,doc);assert.equal(dom.get('data-accent'),'matcha');assert.ok(!dom.has('data-theme'));assert.equal(vars.get('--accent'),ACCENTS.matcha.dark);assert.equal(storage.getItem('theme'),null);
  applyAppearance({theme:'light',accent:'matcha'},win,doc);assert.equal(dom.get('data-theme'),'light');assert.equal(vars.get('--accent'),ACCENTS.matcha.light);assert.equal(storage.getItem('messenger:accent'),'matcha');
});

test('font preferences are validated and reset independently of local theme',async()=>{
  const {FONT_SIZES,fontSize,applyFontSize}=await import('../../frontend/src/utils/appearance.js');
  const attrs=new Map(), doc={documentElement:{setAttribute:(k,v)=>attrs.set(k,v)}};
  assert.deepEqual(Object.keys(FONT_SIZES),['default','smaller','smallest']);
  for(const size of Object.keys(FONT_SIZES)){
    applyFontSize(size,doc);
    assert.equal(attrs.get('data-font-size'),size);
  }
  for(const invalid of [null,undefined,'bad','__proto__',42]){
    assert.equal(fontSize(invalid),'default');
    applyFontSize(invalid,doc);
    assert.equal(attrs.get('data-font-size'),'default');
  }
});
