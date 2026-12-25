import { useEffect, useMemo, useRef, useState } from 'react';
import { api } from '../services/api';
import toast from 'react-hot-toast';

// Keep each response tied to the exact request generation, including refresh.
// A delayed search or load-more response cannot populate a newer list.
export function usePagedApiList(path, key, cursorParam = 'cursor', cursorField = 'next_cursor') {
  const [version, refresh] = useState(0);
  const request = useMemo(() => ({path, version, key, cursorParam, cursorField}), [path, version, key, cursorParam, cursorField]);
  const [result, setResult] = useState(null);
  const [loadingMore, setLoadingMore] = useState(null);
  const extra = useRef(null);
  const current = result?.request === request ? result : null;
  const page = current?.page ?? null;
  const error = current?.error ?? '';
  const more = loadingMore === request;
  const reload = () => refresh(v => v + 1);

  useEffect(() => {
    const controller = new AbortController();
    api(request.path, 'GET', null, true, controller.signal)
      .then(data => {
        if (!controller.signal.aborted) setResult({request, page:data});
      })
      .catch(e => {
        if (!controller.signal.aborted) setResult({request, error:e.message});
      });
    return () => {
      controller.abort();
      extra.current?.abort();
    };
  }, [request]);

  async function loadMore() {
    if (page?.[cursorField] == null || more || (extra.current && !extra.current.signal.aborted)) return;
    const controller = new AbortController();
    extra.current = controller;
    setLoadingMore(request);
    try {
      const next = await api(`${path}&${cursorParam}=${encodeURIComponent(page[cursorField])}`, 'GET', null, true, controller.signal);
      if (!controller.signal.aborted) {
        setResult(previous => {
          if (previous?.request !== request || !previous.page) return previous;
          const items = [...previous.page[key], ...next[key]];
          return {request, page:{...next, [key]:[...new Map(items.map(item => [item.id, item])).values()]}};
        });
      }
    } catch (e) {
      if (!controller.signal.aborted) toast.error(e.message);
    } finally {
      if (extra.current === controller) {
        extra.current = null;
        setLoadingMore(previous => previous === request ? null : previous);
      }
    }
  }

  return {page, error, more, reload, loadMore};
}
