import { useEffect, useRef, useState } from 'react';
import { api } from '../services/api';
import toast from 'react-hot-toast';

// Admin lists use the same cursor contract and cancel stale results on a
// filter change. Keep request/error/retry behavior consistent across tabs.
export function useAdminPagedList(path,key) {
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
    if (!page?.next_cursor || more) return;
    const controller = new AbortController(); extra.current = controller;
    setMore(true);
    try {
      const next = await api(`${path}&cursor=${page.next_cursor}`,'GET',null,true,controller.signal);
      if (!controller.signal.aborted) setPage(previous => ({...next,[key]:[...new Map([...previous[key],...next[key]].map(item=>[item.id,item])).values()]}));
    } catch (e) { if (!controller.signal.aborted) toast.error(e.message); }
    finally { if (extra.current === controller) { extra.current=null; setMore(false); } }
  }
  return {page,error,more,reload,loadMore};
}
