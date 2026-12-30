// GIPHY Web API mapping. Called only by the explicitly consented picker with an
// explicitly consented browser-public key and client fetch implementation
// only after owner/rollout gates. Never send these queries via our backend.
import { createOnlineGifSearch } from './onlineGifSearch.js';

const KEY=/^[A-Za-z0-9_-]{16,128}$/;
const MAX_RESPONSE_BYTES=1024*1024;
const API='https://api.giphy.com/v1/gifs/search';

export const GIPHY_POLICY=Object.freeze({
  attribution:'Powered By GIPHY',
  previewOrigins:Object.freeze(['https://media.giphy.com','https://media0.giphy.com','https://media1.giphy.com','https://media2.giphy.com','https://media3.giphy.com','https://media4.giphy.com','https://i.giphy.com']),
  sourceOrigins:Object.freeze(['https://giphy.com','https://www.giphy.com']),
  preserveProviderOrder:true,
  preserveQuery:true,
  queryLimit:50,
});

async function boundedJSON(response) {
  if(!response.ok||!response.body)throw new Error('GIPHY unavailable');
  const length=response.headers.get('content-length');
  if(length&&Number(length)>MAX_RESPONSE_BYTES)throw new Error('GIPHY response too large');
  const reader=response.body.getReader(), chunks=[];
  let size=0;
  try {
    while(true){
      const {done,value}=await reader.read();
      if(done)break;
      size+=value.byteLength;
      if(size>MAX_RESPONSE_BYTES)throw new Error('GIPHY response too large');
      chunks.push(value);
    }
  } catch(error) {
    await reader.cancel().catch(()=>{});
    throw error;
  } finally { reader.releaseLock(); }
  const bytes=new Uint8Array(size);
  let offset=0;
  for(const chunk of chunks){bytes.set(chunk,offset);offset+=chunk.byteLength;}
  return JSON.parse(new TextDecoder('utf-8',{fatal:true}).decode(bytes));
}

export function createGiphySearch({apiKey,fetchImpl,onChange}) {
  if(typeof apiKey!=='string'||!KEY.test(apiKey)||typeof fetchImpl!=='function')
    throw new TypeError('GIPHY configuration unavailable');
  const adapter={
    async search({query,cursor,limit,signal}) {
      const offset=cursor===null?0:Number(cursor);
      if(!Number.isInteger(offset)||offset<0||offset>4999||cursor!==null&&String(offset)!==cursor)
        throw new Error('GIPHY pagination unavailable');
      const url=new URL(API);
      url.search=new URLSearchParams({api_key:apiKey,q:query,limit:String(limit),offset:String(offset),rating:'g'}).toString();
      const requestController=new AbortController();
      const forwardAbort=()=>requestController.abort();
      if(signal.aborted)throw new Error('GIPHY request cancelled');
      signal.addEventListener('abort',forwardAbort,{once:true});
      const timer=setTimeout(()=>requestController.abort(),10000);
      try {
        const response=await fetchImpl(url.href,{
          method:'GET',mode:'cors',credentials:'omit',cache:'no-store',
          redirect:'error',referrerPolicy:'no-referrer',signal:requestController.signal,
        });
        const raw=await boundedJSON(response);
        const page=raw?.pagination;
        if(raw?.meta?.status!==200 || !Array.isArray(raw?.data)||raw.data.length>limit||
          !Number.isInteger(page?.count)||page.count!==raw.data.length||page.offset!==offset||
          !Number.isInteger(page.total_count)||page.total_count<0)
          throw new Error('GIPHY response unavailable');
        // GIPHY prohibits rearranging/filtering returned search results. The
        // controller validates the whole page, and rejects it if any item is
        // malformed or does not meet the provider-requested G rating.
        const items=raw.data.map(item=>({
          id:item?.id,title:item?.title||'GIF',safe:item?.rating==='g'&&item?.type==='gif',
          previewUrl:item?.images?.fixed_height_small?.webp||item?.images?.fixed_height_small?.url,
          sourceUrl:item?.url,credit:item?.user?.username||item?.username||item?.user?.display_name||item?.source_tld||null,
        }));
        const next=offset+page.count;
        return {items,nextCursor:page.count>0&&next<page.total_count&&next<=4999?String(next):null};
      } finally {
        clearTimeout(timer);
        signal.removeEventListener('abort',forwardAbort);
      }
    },
  };
  return createOnlineGifSearch({adapter,policy:GIPHY_POLICY,onChange});
}
