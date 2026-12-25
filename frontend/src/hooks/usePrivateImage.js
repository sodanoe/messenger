import { useEffect, useState } from 'react';
import { api } from '../services/api';
import useAppStore from '../store/useAppStore';

// Приватные файлы доступны только через API с Bearer; URL из storage
// (например /media/...) передаём API-клиенту без ручного добавления префикса.
export function usePrivateImage(path) {
  const hasSession = useAppStore(state => Boolean(state.token));
  const sessionVersion = useAppStore(state => state.sessionVersion);
  const [image, setImage] = useState(null);
  useEffect(() => {
    if (!hasSession || !path?.startsWith('/media/')) return;
    const controller = new AbortController();
    let url;
    api(path, 'GET', null, true, controller.signal).then(blob => {
      if (controller.signal.aborted || !blob.type.startsWith('image/')) return;
      url = URL.createObjectURL(blob);
      setImage({ path, sessionVersion, url });
    }).catch(() => {
      if (!controller.signal.aborted) setImage(null);
    });
    return () => {
      controller.abort();
      if (url) URL.revokeObjectURL(url);
    };
  }, [path, hasSession, sessionVersion]);
  return hasSession && image?.path === path && image?.sessionVersion === sessionVersion
    ? image.url : null;
}
