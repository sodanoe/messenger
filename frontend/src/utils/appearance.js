// A single accessible accent catalog. Theme controls the surfaces, independently
// of the chosen accent. The application stores only the two local preferences.
export const ACCENTS = Object.freeze({
  ai: {label:'Ай (индиго)',dark:'#8FA8F5',light:'#34489C'},
  fuji: {label:'Фудзи (глициния)',dark:'#B3A0EC',light:'#5E46A8'},
  sakura: {label:'Сакура',dark:'#F08FAE',light:'#A62955'},
  matcha: {label:'Матча',dark:'#A3C585',light:'#456427'},
  kaki: {label:'Каки (хурма)',dark:'#F29A5C',light:'#923B0C'},
  teal: {label:'Бирюза',dark:'#75D5CD',light:'#105F61'},
  amber: {label:'Янтарь',dark:'#F4C66F',light:'#805000'},
  red: {label:'Красный',dark:'#F3A0A3',light:'#A52B34'},
});
export const FONT_SIZES = Object.freeze({default:'По умолчанию', smaller:'Меньше', smallest:'Ещё меньше'});
export function fontSize(value) {return Object.hasOwn(FONT_SIZES,value)?value:'default';}
export function applyFontSize(value,doc=document) {
  doc.documentElement.setAttribute('data-font-size',fontSize(value));
}
export const DEFAULT_ACCENT = 'ai';
const KEY='messenger:accent';
const THEMES=new Set(['system','light','dark']);
const HEX=/^#[0-9a-f]{6}$/i;
const hex = colors => '#' + colors.map(x=>Math.max(0,Math.min(255,Math.round(x))).toString(16).padStart(2,'0')).join('');
function rgb(color) {
  if(!HEX.test(color)) throw new TypeError('Expected six-digit RGB color');
  return [1,3,5].map(i=>parseInt(color.slice(i,i+2),16));
}
export function mixColor(a,b,weight) {return hex(rgb(a).map((part,i)=>part*(1-weight)+rgb(b)[i]*weight));}
function luminance(color) {
  const values=rgb(color).map(x=>{const v=x/255;return v<=.04045?v/12.92:((v+.055)/1.055)**2.4;});
  return values[0]*.2126+values[1]*.7152+values[2]*.0722;
}
export function contrastRatio(a,b) {const x=luminance(a),y=luminance(b);return (Math.max(x,y)+.05)/(Math.min(x,y)+.05);}
export function readAppearance(storage) {
  try {
    const source=storage ?? globalThis.localStorage;
    const theme=source.getItem('theme');
    const accent=source.getItem(KEY);
    // The retired purple theme becomes dark + violet. Existing explicit
    // light/dark/system choices continue to work and can select any accent.
    return {theme:theme==='purple'?'dark':THEMES.has(theme)?theme:'system',
      accent:Object.hasOwn(ACCENTS,accent)?accent:theme==='purple'?'fuji':DEFAULT_ACCENT};
  } catch {return {theme:'system',accent:DEFAULT_ACCENT};}
}
export function accentTokens(accent, mode) {
  const key=Object.hasOwn(ACCENTS,accent)?accent:DEFAULT_ACCENT;
  const dark=mode==='dark';
  const color=ACCENTS[key][dark?'dark':'light'];
  const hover=mixColor(color,dark?'#FFFFFF':'#000000',.1);
  const on=dark?'#11151C':'#FFFFFF';
  return {color,hover,on,rgb:rgb(color).join(', '),muted:`rgba(${rgb(color).join(', ')}, 0.10)`,soft:`rgba(${rgb(color).join(', ')}, 0.55)`,gradient:`linear-gradient(135deg, ${hover}, ${color})`};
}
let current;
export function applyAppearance(preference,win=window,doc=document) {
  const theme=THEMES.has(preference.theme)?preference.theme:'system';
  const accent=Object.hasOwn(ACCENTS,preference.accent)?preference.accent:DEFAULT_ACCENT;
  current={theme,accent};
  const mode=theme==='system'?(win.matchMedia('(prefers-color-scheme: dark)').matches?'dark':'light'):theme;
  const root=doc.documentElement,t=accentTokens(accent,mode);
  if(theme==='system') root.removeAttribute('data-theme');else root.setAttribute('data-theme',theme);
  root.setAttribute('data-accent',accent);
  const vars={'--accent':t.color,'--accent-hover':t.hover,'--on-accent':t.on,'--accent-muted':t.muted,'--accent-soft':t.soft,'--accent-gradient':t.gradient,'--accent-rgb':t.rgb};
  for(const [name,value] of Object.entries(vars))root.style.setProperty(name,value);
  try {if(theme==='system')win.localStorage.removeItem('theme');else win.localStorage.setItem('theme',theme);win.localStorage.setItem(KEY,accent);} catch { /* blocked storage is session-only */ }
}
export function installAppearance(win=window,doc=document) {
  let storage;
  try {storage=win.localStorage;} catch { /* use fallback */ }
  applyAppearance(readAppearance(storage),win,doc);
  const media=win.matchMedia('(prefers-color-scheme: dark)');
  function update() {if(current?.theme==='system')applyAppearance(current,win,doc);}
  media.addEventListener('change',update);
  return ()=>media.removeEventListener('change',update);
}
