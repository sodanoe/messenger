import {test} from 'node:test';
import assert from 'node:assert/strict';
import {visibleViewport, installViewport, isTouchLayout} from '../../frontend/src/utils/viewport.js';

test('visual keyboard resize and pan use CSS pixels, independent of user agent', () => {
  const visual = Object.assign(new EventTarget(), {height:420, width:390, scale:1, offsetTop:64});
  const win = Object.assign(new EventTarget(), {visualViewport:visual, innerHeight:844, innerWidth:390});
  const properties = new Map();
  const frames = new Map();
  let nonce = 0;
  win.requestAnimationFrame = fn => {frames.set(++nonce,fn); return nonce;};
  win.cancelAnimationFrame = id => frames.delete(id);
  const flush = () => {for (const [id, fn] of [...frames]) {frames.delete(id); fn();}};
  const dispose = installViewport(win,{style:{setProperty:(key,value) => properties.set(key,value)}});
  assert.equal(properties.get('--app-height'),'420px');
  assert.equal(properties.get('--app-top'),'64px');
  visual.height = 380;
  visual.offsetTop = 90;
  visual.dispatchEvent(new Event('resize'));
  visual.dispatchEvent(new Event('scroll'));
  assert.equal(frames.size,1);
  flush();
  assert.equal(properties.get('--app-height'),'380px');
  assert.equal(properties.get('--app-top'),'90px');
  Object.assign(visual,{height:844,offsetTop:0});
  visual.dispatchEvent(new Event('resize'));
  flush();
  assert.equal(properties.get('--app-height'),'844px');
  assert.equal(properties.get('--app-top'),'0px');
  dispose();
  visual.dispatchEvent(new Event('resize'));
  assert.equal(frames.size,0);
});

test('pinch zoom stays browser-controlled and old browsers use layout fallback', () => {
  const win = {innerHeight:800, innerWidth:360, visualViewport:{height:400,width:180,offsetTop:120,scale:2}};
  assert.deepEqual(visibleViewport(win),{height:800,width:360,top:0});
  delete win.visualViewport;
  assert.deepEqual(visibleViewport(win),{height:800,width:360,top:0});
  assert.equal(isTouchLayout({matchMedia:() => ({matches:true})}),true);
});

test('touch focus pairs delayed visual-only height/pan once, with bounded zero-offset fallback', () => {
  const visual=Object.assign(new EventTarget(),{height:844,width:390,scale:1,offsetTop:0});
  const win=Object.assign(new EventTarget(),{visualViewport:visual,innerHeight:844,innerWidth:390,matchMedia:()=>({matches:true})});
  const frames=new Map(), timers=new Map(), props=new Map();
  let nonce=0;
  win.requestAnimationFrame=fn=>{frames.set(++nonce,fn);return nonce;};
  win.cancelAnimationFrame=id=>frames.delete(id);
  win.setTimeout=(fn,ms)=>{assert.equal(ms,64);timers.set(++nonce,fn);return nonce;};
  win.clearTimeout=id=>timers.delete(id);
  const flush=()=>{for(const [id,fn] of [...frames]){frames.delete(id);fn();}};
  const expire=()=>{for(const [id,fn] of [...timers]){timers.delete(id);fn();}flush();};
  const focus=()=>{const event=new Event('focusin');Object.defineProperty(event,'target',{value:{matches:()=>true}});win.dispatchEvent(event);};
  const set=(height,top,event='resize')=>{Object.assign(visual,{height,offsetTop:top});visual.dispatchEvent(new Event(event));flush();};
  const dispose=installViewport(win,{style:{setProperty:(key,value)=>props.set(key,value)}});
  focus();set(417,0);
  assert.equal(props.get('--app-height'),'844px');
  assert.equal(timers.size,1);
  set(417,380,'scroll');
  assert.equal(props.get('--app-height'),'417px');
  assert.equal(props.get('--app-top'),'380px');
  assert.equal(timers.size,0);

  win.dispatchEvent(new Event('focusout'));set(844,0);
  focus();set(417,0); // genuine zero offset: same single bounded delay
  expire();
  assert.equal(props.get('--app-height'),'417px');
  assert.equal(props.get('--app-top'),'0px');

  win.dispatchEvent(new Event('focusout'));set(844,0);
  focus();set(417,0);visual.offsetTop=380; // silent WebKit top correction
  expire();
  assert.equal(props.get('--app-top'),'380px');
  assert.equal(props.get('--app-height'),'417px');

  win.dispatchEvent(new Event('focusout'));set(844,0);
  focus();win.innerHeight=417;set(417,0); // layout-resizing keyboard
  assert.equal(props.get('--app-height'),'417px');
  assert.equal(timers.size,0);

  win.innerHeight=844;win.dispatchEvent(new Event('focusout'));set(844,0);
  focus();set(417,0);assert.equal(timers.size,1);
  win.dispatchEvent(new Event('orientationchange'));flush();
  assert.equal(timers.size,0);
  assert.equal(props.get('--app-height'),'417px');

  win.dispatchEvent(new Event('focusout'));set(844,0);
  focus();set(417,48); // a paired pan is immediate
  assert.equal(props.get('--app-height'),'417px');
  assert.equal(props.get('--app-top'),'48px');
  assert.equal(timers.size,0);

  win.dispatchEvent(new Event('focusout'));set(844,0);
  focus();set(417,0);
  assert.equal(timers.size,1);
  dispose();
  assert.equal(frames.size,0);
  assert.equal(timers.size,0);
});
