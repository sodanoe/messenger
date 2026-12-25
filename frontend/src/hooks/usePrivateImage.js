import { useEffect, useState } from 'react';
import { api } from '../services/api';
import { createPrivateImageCache } from '../services/privateImageCache';
import useAppStore from '../store/useAppStore';

const cache = createPrivateImageCache({
  load: (path, signal) => api(path, 'GET', null, true, signal),
});
// Never retain image URLs across sign-out or a new session.
useAppStore.subscribe((state, previous) => {
  if (state.sessionVersion !== previous.sessionVersion || (!state.token && previous.token)) {
    cache.clear();
  }
});

export function usePrivateImage(path) {
  const hasSession = useAppStore(state => Boolean(state.token));
  const sessionVersion = useAppStore(state => state.sessionVersion);
  const [image, setImage] = useState(null);
  const allowed = hasSession && path?.startsWith('/media/') && !path.endsWith('.bin');
  useEffect(() => {
    if (!allowed) return;
    const reference = cache.acquire(path, sessionVersion);
    let active = true;
    reference.promise.then(url => {
      if (active) setImage({ path, sessionVersion, url });
    }).catch(() => {
      if (active) setImage(null);
    });
    return () => {
      active = false;
      reference.release();
    };
  }, [path, allowed, sessionVersion]);
  if (!allowed) return null;
  // Re-mounted virtual rows can render the existing Blob URL immediately.
  const cached = cache.peek(path, sessionVersion);
  return image?.path === path && image?.sessionVersion === sessionVersion && image.url === cached
    ? image.url : cached;
}
