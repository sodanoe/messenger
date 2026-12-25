import { useEffect, useState } from 'react';
import { currentBuild } from '../utils/currentBuild';
import { checkBuild } from '../utils/buildUpdate';

const INTERVAL_MS = 45000;

export function useBuildUpdate() {
  const [available, setAvailable] = useState(null);
  useEffect(() => {
    if (!import.meta.env.PROD) return;
    let active = true;
    let pending = null;

    async function check() {
      if (!active || document.hidden || pending) return;
      const controller = new AbortController();
      pending = controller;
      const timeout = setTimeout(() => controller.abort(), 8000);
      try {
        const result = await checkBuild(currentBuild, {signal:controller.signal});
        if (active && !controller.signal.aborted && result !== undefined) setAvailable(result);
      } catch {
        // A temporary network error or SPA fallback must not flash a warning.
      } finally {
        clearTimeout(timeout);
        if (pending === controller) pending = null;
      }
    }

    check();
    const timer = setInterval(check, INTERVAL_MS);
    document.addEventListener('visibilitychange', check);
    window.addEventListener('focus', check);
    window.addEventListener('online', check);
    window.addEventListener('msng:lazy-load-error', check);
    window.addEventListener('vite:preloadError', check);
    return () => {
      active = false;
      pending?.abort();
      clearInterval(timer);
      document.removeEventListener('visibilitychange', check);
      window.removeEventListener('focus', check);
      window.removeEventListener('online', check);
      window.removeEventListener('msng:lazy-load-error', check);
      window.removeEventListener('vite:preloadError', check);
    };
  }, []);
  return available;
}
