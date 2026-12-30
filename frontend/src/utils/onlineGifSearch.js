// Transport-independent, ephemeral search state. No provider is registered by
// the application yet: callers must explicitly inject an approved adapter and
// fixed origin policy. This module has no browser storage, media download,
// upload, telemetry, account/chat identity, or default network request.
export const GIF_SEARCH_PAGE_SIZE = 12;
const QUERY_LIMIT = 100;
const RESULT_LIMIT = 48;
const CURSOR_LIMIT = 256;
function containsControl(value) {
  for (const character of value) {
    const code = character.codePointAt(0);
    if (code < 32 || (code >= 127 && code <= 159) || /\p{Cf}/u.test(character)) return true;
  }
  return false;
}

function safeText(value,limit) {
  return typeof value === 'string' && value.length > 0 && value.length <= limit && !containsControl(value);
}
function allowedHttpsUrl(value,origins) {
  if (!safeText(value,2048) || value!==value.trim() || !value.startsWith('https://') || value.includes('\\')) return null;
  try {
    const url = new URL(value);
    if (url.protocol !== 'https:' || url.username || url.password || !origins.has(url.origin)) return null;
    // Keep provider-supplied path/query parameters exactly as received.
    return value;
  } catch { return null; }
}
function fixedOrigins(values) {
  if (!Array.isArray(values) || !values.length) throw new TypeError('missing approved GIF origins');
  const result = new Set();
  for (const value of values) {
    const url = new URL(value);
    if (url.protocol !== 'https:' || url.username || url.password || url.origin !== value)
      throw new TypeError('expected exact HTTPS origin');
    result.add(value);
  }
  return result;
}

function readPage(raw,previewOrigins,sourceOrigins,preserveOrder) {
  if (!raw || !Array.isArray(raw.items) || raw.items.length > GIF_SEARCH_PAGE_SIZE)
    throw new Error('invalid GIF provider page');
  const items = [];
  for (const item of raw.items) {
    if (!item || !safeText(item.id,128) || !safeText(item.title,200) || item.safe !== true) {
      if(preserveOrder)throw new Error('invalid GIF provider page');
      continue;
    }
    const previewUrl=allowedHttpsUrl(item.previewUrl,previewOrigins);
    const sourceUrl=allowedHttpsUrl(item.sourceUrl,sourceOrigins);
    if (!previewUrl || !sourceUrl || (item.credit != null&&!safeText(item.credit,200))) {
      if(preserveOrder)throw new Error('invalid GIF provider page');
      continue;
    }
    // Never preserve adapter-private metadata, user identifiers, binary
    // payloads, HTML markup, or arbitrary request destinations.
    items.push(Object.freeze({id:item.id,title:item.title,previewUrl,sourceUrl,...(item.credit!=null?{credit:item.credit}:{})}));
  }
  // An opaque continuation is never an endpoint or URL. Adapters encode it
  // as a provider parameter, not a destination.
  const cursor = raw.nextCursor == null || raw.nextCursor === '' ? null : raw.nextCursor;
  if (cursor !== null && (!safeText(cursor,CURSOR_LIMIT) || !cursor.trim())) throw new Error('invalid GIF provider cursor');
  return {items,cursor};
}

export function createOnlineGifSearch({adapter=null,policy=null,onChange=()=>{}}={}) {
  if (Boolean(adapter)!==Boolean(policy)) throw new TypeError('GIF adapter and policy must be configured together');
  const available=Boolean(adapter && policy);
  if (available && typeof adapter.search !== 'function') throw new TypeError('missing GIF search adapter');
  const previewOrigins=available?fixedOrigins(policy.previewOrigins):new Set();
  const sourceOrigins=available?fixedOrigins(policy.sourceOrigins):new Set();
  if (available && !safeText(policy.attribution,100)) throw new TypeError('missing GIF attribution');
  const preserveOrder=available&&policy.preserveProviderOrder===true;
  const queryLimit=available?policy.queryLimit??QUERY_LIMIT:QUERY_LIMIT;
  if(!Number.isInteger(queryLimit)||queryLimit<1||queryLimit>QUERY_LIMIT)throw new TypeError('invalid GIF query bound');
  let accepted=false,closed=false,operation=0,controller=null,query='',cursor=null;
  const attribution=available?policy.attribution:null;
  let state=Object.freeze({status:available?'consent-required':'disabled',items:Object.freeze([]),hasMore:false,attribution});
  function publish(status,items=[],hasMore=false) {
    state=Object.freeze({status,items:Object.freeze(items),hasMore,attribution});
    // A view observer cannot interrupt consent/abort or transport state.
    try { onChange(state); } catch { /* do not expose observer errors or queries */ }
  }
  function cancel() {
    operation++;
    controller?.abort();
    controller=null;
  }
  function reset() {
    cancel();
    query='';
    cursor=null;
  }
  function revoke() {
    accepted=false;
    reset();
    publish(available&&!closed?'consent-required':'disabled');
  }
  async function fetchPage(append) {
    if (!accepted || closed) return false;
    const previousItems=append?state.items:[];
    const requestCursor=append?cursor:null;
    cancel();
    const id=operation;
    const requestQuery=query;
    const signal=(controller=new AbortController()).signal;
    publish('searching',previousItems);
    // An observer may synchronously close/revoke or start a new search.
    // Never invoke a transport after that invalidates this operation.
    if (closed || !accepted || id!==operation) return false;
    try {
      // Only the explicit query, bounded page parameters and abort signal
      // reach the adapter. No Messenger tokens, cookie context or account id.
      const raw=await adapter.search({query:requestQuery,cursor:requestCursor,limit:GIF_SEARCH_PAGE_SIZE,signal});
      if (closed || !accepted || id!==operation) return false;
      const page=readPage(raw,previewOrigins,sourceOrigins,preserveOrder);
      if(preserveOrder&&previousItems.length+page.items.length>RESULT_LIMIT)throw new Error('GIF page too large');
      const seen=new Set(previousItems.map(item=>item.id));
      const items=[...previousItems];
      for(const item of page.items) {
        if((preserveOrder||!seen.has(item.id))&&items.length<RESULT_LIMIT) {
          seen.add(item.id);
          items.push(item);
        }
      }
      // Stop an empty/repeating page (including all filtered results), or a
      // repeated cursor; never loop a provider continuation automatically.
      cursor=items.length>previousItems.length && (preserveOrder?items.length<=RESULT_LIMIT-GIF_SEARCH_PAGE_SIZE:items.length<RESULT_LIMIT) && page.cursor!==requestCursor ? page.cursor:null;
      publish(items.length?'ready':'empty',items,Boolean(cursor));
      return true;
    } catch {
      if (!closed && accepted && id===operation) {
        cursor=null;
        // Don't expose or log provider messages: they may contain the query
        // or a credential. The UI can localize this generic state.
        publish('error',previousItems);
      }
      return false;
    } finally {
      if (id===operation) controller=null;
    }
  }
  return Object.freeze({
    snapshot:()=>state,
    acceptDisclosure() {
      if (!available || closed || accepted) return false;
      accepted=true;
      publish('idle');
      return true;
    },
    revoke,
    async submit(value) {
      if (!accepted || closed) return false;
      reset();
      const normalized=typeof value==='string'?(policy?.preserveQuery===true?value:value.trim()):'';
      if (!normalized.trim()||!safeText(normalized,queryLimit)) {
        publish('idle');
        return false;
      }
      query=normalized;
      return fetchPage(false);
    },
    async more() {
      if (!accepted || closed || state.status!=='ready' || !cursor) return false;
      return fetchPage(true);
    },
    close() {
      closed=true;
      revoke();
    },
  });
}
