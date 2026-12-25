import { useEffect, useRef, useState } from 'react';
import { api } from '../services/api';
import toast from 'react-hot-toast';

// List pagination and stale-request cancellation, shared by account and
// session management. Cursor/offset fields are explicit contracts.
export function usePagedApiList(path,key,cursorParam = 'cursor',cursorField = 'next_cursor') {
  const [page,setPage] = useState(null);
  const [version,refresh] = useState(0);
  const [error,setError] = useState('');
  const [more,setMore] = useState(false);
  const extra = useRef(null);
  const reload = () => refresh(v=>v+1);
  useEffect(() => {
    const controller = new AbortController();
    extra.current?.abort();
    setPage(null); setMore(false); setError('');
    api(path,'GET',null,true,controller.signal)
      .then(data => { if (!controller.signal.aborted) setPage(data); })
      .catch(e => { if (!controller.signal.aborted) setError(e.message); });
    return () => { controller.abort(); extra.current?.abort(); };
  }, [path,version]);
  async function loadMore() {
    if (page?.[cursorField] == null || more) return;
    const controller = new AbortController(); extra.current = controller;
    setMore(true);
    try {
      const next = await api(`${path}&${cursorParam}=${encodeURIComponent(page[cursorField])}`,'GET',null,true,controller.signal);
      if (!controller.signal.aborted) setPage(previous => ({...next,[key]:[...new Map([...previous[key],...next[key]].map(item=>[item.id,item])).values()]}));
    } catch (e) { if (!controller.signal.aborted) toast.error(e.message); }
    finally { if (extra.current === controller) { extra.current=null; setMore(false); } }
  }
  return {page,error,more,reload,loadMore};
}
