import { useEffect, useRef } from 'react';
import { useNotifications } from './useNotifications';
import { startTransport } from '../realtime/transport';
import { createSync } from '../realtime/sync';
import { receive } from '../realtime/events';
import useAppStore from '../store/useAppStore';

export function useWebSocket() {
  const wsRef = useRef(null);
  const { notifyUser } = useNotifications();
  const token = useAppStore(s => s.token);

  useEffect(() => {
    if (!token) return;
    const sync = createSync();
    const stop = startTransport(wsRef, {
      onOpen() {
        useAppStore.getState().setOnlineContacts([]);
        sync.refresh();
        if(typeof window!=='undefined'&&typeof window.dispatchEvent==='function')window.dispatchEvent(new Event('msng:chat-categories-updated'));
      },
      onMessage: msg => receive(msg, sync, notifyUser),
      onGap: sync.pause,
      onResume: sync.refresh,
    });
    // Repair an isolated lost publish even when the socket stays healthy.
    const check = setInterval(() => {
      if (typeof document === 'undefined' || !document.hidden) sync.refresh();
    }, 60000);
    return () => {
      clearInterval(check);
      stop();
      sync.close();
    };
  }, [token, notifyUser]);

  return { wsRef };
}
