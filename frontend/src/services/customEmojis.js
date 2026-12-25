import { api } from './api';
import useAppStore from '../store/useAppStore';

const STALE_MS = 60_000;
let session = null;
let loadedAt = 0;
let pending = null;

export function refreshCustomEmojis(force = false) {
  const state = useAppStore.getState();
  if (session !== state.sessionVersion) {
    pending?.controller.abort();
    pending = null;
    loadedAt = 0;
    session = state.sessionVersion;
  }
  if (!state.token) return Promise.resolve([]);
  if (!force && pending) return pending.promise;
  if (!force && loadedAt && Date.now() - loadedAt < STALE_MS) return Promise.resolve(state.customEmojis);
  pending?.controller.abort();
  const controller = new AbortController();
  const current = {controller,promise:null};
  const version = session;
  pending = current;
  current.promise = api('/emojis/', 'GET', null, true, controller.signal).then(result => {
    const live = useAppStore.getState();
    if (controller.signal.aborted || pending !== current || live.sessionVersion !== version) return [];
    const items = result?.emojis || [];
    live.setCustomEmojis(items);
    loadedAt = Date.now();
    return items;
  }).finally(() => { if (pending === current) pending = null; });
  return current.promise;
}
