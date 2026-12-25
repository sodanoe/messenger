import { useCallback, useEffect, useRef, useState } from 'react';
import { listUsers } from '../services/users';
import useAppStore from '../store/useAppStore';

// Mount a directory view keyed by its query. Requests are aborted on unmount,
// cursor pages are deduplicated and retries use the failed cursor.
export function usePeopleDirectory(query) {
  const revision = useAppStore(s => s.contactRevision);
  const [page, setPage] = useState(null);
  const [loading, setLoading] = useState(true);
  const [error, setError] = useState(false);
  const request = useRef(null);
  const failedCursor = useRef(null);

  const load = useCallback(async (cursor = null) => {
    if (request.current) return;
    const controller = new AbortController();
    request.current = controller;
    setLoading(true);
    setError(false);
    try {
      const result = await listUsers(query, cursor, controller.signal);
      if (controller.signal.aborted) return;
      setPage(previous => ({
        revision,
        users: [...new Map([...(cursor == null || previous?.revision !== revision ? [] : previous.users), ...result.users].map(user => [user.id, user])).values()],
        next_cursor: result.next_cursor,
      }));
    } catch {
      if (!controller.signal.aborted) {
        failedCursor.current = cursor;
        setError(true);
      }
    } finally {
      if (request.current === controller) {
        request.current = null;
        setLoading(false);
      }
    }
  }, [query, revision]);

  useEffect(() => {
    const timer = setTimeout(() => load(), query ? 250 : 0);
    return () => {
      clearTimeout(timer);
      request.current?.abort();
      request.current = null;
    };
  }, [load, query]);

  const current = page?.revision === revision ? page : null;
  return {
    users: current?.users || [],
    nextCursor: current?.next_cursor ?? null,
    loading: loading || (!current && !error),
    error,
    retry: () => load(failedCursor.current),
    loadMore: () => { if (current?.next_cursor != null) load(current.next_cursor); },
  };
}
