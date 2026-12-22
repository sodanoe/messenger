import { useEffect } from 'react';
import { uploadMedia } from '../services/api';
import useAppStore from '../store/useAppStore';
import toast from 'react-hot-toast';

export function useMediaUpload() {
  const currentChat = useAppStore((s) => s.currentChat);
  const pendingMedia = useAppStore((s) => s.pendingMedia);
  const isUploading = useAppStore((s) => s.isUploading);
  const setPendingMedia = useAppStore((s) => s.setPendingMedia);
  const setIsUploading = useAppStore((s) => s.setIsUploading);
  const removePendingMedia = useAppStore((s) => s.removePendingMedia);

  async function handleFile(file) {
    const state = useAppStore.getState();
    if (!file || !state.currentChat || state.isUploading) return;
    const isCurrent = () => useAppStore.getState().chatVersion === state.chatVersion;
    if (file.size > 20 * 1024 * 1024) {
      toast.error('Файл слишком большой (макс 20MB)');
      return;
    }
    setIsUploading(true);
    try {
      const previewUrl = await new Promise((resolve, reject) => {
        const reader = new FileReader();
        reader.onload = () => resolve(reader.result);
        reader.onerror = () => reject(new Error('Не удалось прочитать файл'));
        reader.onabort = () => reject(new Error('Чтение файла отменено'));
        reader.readAsDataURL(file);
      });
      if (!isCurrent()) return;
      setPendingMedia({ id: null, url: null, previewUrl });
      const data = await uploadMedia(file);
      if (isCurrent()) setPendingMedia({ id: data.id, url: data.url, previewUrl });
    } catch (e) {
      if (!isCurrent()) return;
      toast.error('Ошибка загрузки: ' + e.message);
      removePendingMedia();
    } finally {
      if (isCurrent()) setIsUploading(false);
    }
  }

  useEffect(() => {
    function onPaste(e) {
      if (!currentChat) return;
      const items = e.clipboardData?.items;
      if (!items) return;
      for (const item of items) {
        if (item.type.startsWith('image/')) {
          e.preventDefault();
          const f = item.getAsFile();
          if (f) handleFile(f);
          break;
        }
      }
    }
    document.addEventListener('paste', onPaste);
    return () => document.removeEventListener('paste', onPaste);
  }, [currentChat]);

  return { pendingMedia, isUploading, handleFile, removePending: removePendingMedia };
}