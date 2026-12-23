import { API_BASE } from '../config';
import { api } from '../services/api';

export function startTransport(ref, { onOpen, onMessage, onGap, onResume }) {
  let stopped = false;
  let generation = 0;
  let reconnect;
  let watchdog;
  let heartbeat;
  let delay = 1000;

  function disconnect() {
    generation++;
    clearTimeout(reconnect);
    clearTimeout(watchdog);
    clearInterval(heartbeat);
    const socket = ref.current;
    ref.current = null;
    if (socket) {
      socket.onclose = socket.onmessage = socket.onopen = socket.onerror = null;
      socket.close();
    }
  }

  function lost() {
    if (stopped) return;
    disconnect();
    onGap();
    reconnect = setTimeout(connect, delay);
    delay = Math.min(delay * 2, 30000);
  }

  function ping() {
    const socket = ref.current;
    if (!socket || socket.readyState !== WebSocket.OPEN) return;
    clearTimeout(watchdog);
    watchdog = setTimeout(lost, 10000);
    try { socket.send('ping:sync'); } catch { lost(); }
  }

  async function connect() {
    if (stopped) return;
    disconnect();
    const run = generation;
    try {
      const { ticket } = await api('/auth/ws/ticket', 'POST', null, true, AbortSignal.timeout(10000));
      if (run !== generation) return;
      const socket = new WebSocket(API_BASE().replace(/^http/, 'ws') + '/ws?ticket=' + encodeURIComponent(ticket));
      ref.current = socket;
      watchdog = setTimeout(lost, 12000);
      socket.onopen = () => {
        if (run !== generation) return;
        clearTimeout(watchdog);
        delay = 1000;
        heartbeat = setInterval(ping, 20000);
        onOpen();
      };
      socket.onmessage = ({ data }) => {
        if (run !== generation) return;
        let msg;
        try { msg = JSON.parse(data); } catch { return; }
        if (!msg?.type) return;
        if (msg.type === 'pong') clearTimeout(watchdog);
        else onMessage(msg);
      };
      socket.onerror = socket.onclose = () => { if (run === generation) lost(); };
    } catch {
      if (run === generation) lost();
    }
  }

  function resume() {
    if (stopped || (typeof document !== 'undefined' && document.hidden)) return;
    if (ref.current?.readyState === WebSocket.OPEN) {
      ping();
      onResume();
    } else {
      connect();
    }
  }

  if (typeof window !== 'undefined') {
    window.addEventListener('online', resume);
    window.addEventListener('pageshow', resume);
    document.addEventListener('visibilitychange', resume);
  }
  connect();
  return () => {
    stopped = true;
    disconnect();
    if (typeof window !== 'undefined') {
      window.removeEventListener('online', resume);
      window.removeEventListener('pageshow', resume);
      document.removeEventListener('visibilitychange', resume);
    }
  };
}
