import { useEffect, useState } from 'react';
import { api } from '../services/api';

// Доступ к файлам через тот же Bearer и refresh, что и у остальных запросов.
// Не передаём токены в URL, не сохраняем файлы между сеансами.
export function usePrivateImage(path) {
  const [image, setImage] = useState(null);
  useEffect(() => {
    if (!path?.startsWith('/media/')) return;
    let active = true;
    let url;
    api(path).then(blob => {
      if (!active || !blob.type.startsWith('image/')) return;
      url = URL.createObjectURL(blob);
      setImage({ path, url });
    }).catch(() => {
      if (active) setImage(null);
    });
    return () => {
      active = false;
      if (url) URL.revokeObjectURL(url);
    };
  }, [path]);
  return image && image.path === path ? image.url : null;
}
