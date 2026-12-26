import { tr } from '../i18n';
import { useEffect } from 'react';
import { checkUploadPolicy, isImageUpload, uploadMedia } from '../services/api';
import useAppStore from '../store/useAppStore';
import toast from 'react-hot-toast';

async function handleFile(file) {
  const state = useAppStore.getState();
  const {setPendingMedia, setIsUploading, removePendingMedia} = state;
  if (!file || !state.currentChat || state.currentChat.archived || state.currentChat.peer_active === false || state.isUploading || state.directDraftSends[state.currentChat.id]) return;
  const isCurrent = () => {
    const live = useAppStore.getState();
    return live.sessionVersion === state.sessionVersion && live.chatVersion === state.chatVersion;
  };
  let staged = false;
  setIsUploading(true);
  try {
    const policy = await checkUploadPolicy(file);
    if (!isCurrent()) return;
    const previewUrl = isImageUpload(file) ? await new Promise((resolve, reject) => {
      const reader = new FileReader();
      reader.onload = () => resolve(reader.result);
      reader.onerror = () => reject(new Error(tr("Не удалось прочитать файл")));
      reader.onabort = () => reject(new Error(tr("Чтение файла отменено")));
      reader.readAsDataURL(file);
    }) : null;
    if (!isCurrent()) return;
    staged = true;
    setPendingMedia({ id: null, url: null, previewUrl, original_name: file.name, size: file.size });
    const data = await uploadMedia(file, policy, isCurrent);
    if (isCurrent()) setPendingMedia({ ...data, previewUrl });
  } catch (e) {
    if (!isCurrent()) return;
    toast.error("" + tr("Ошибка загрузки:") + " " + e.message);
    if (staged) removePendingMedia();
  } finally {
    if (isCurrent()) setIsUploading(false);
  }
}


export function useMediaUpload() {
  const currentChat = useAppStore((s) => s.currentChat);
  const pendingMedia = useAppStore((s) => s.pendingMedia);
  const isUploading = useAppStore((s) => s.isUploading);
  const removePendingMedia = useAppStore((s) => s.removePendingMedia);

  useEffect(() => {
    function onPaste(e) {
      if (!currentChat || currentChat.archived || currentChat.peer_active === false) return;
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
