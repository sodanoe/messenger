import { tr } from '../i18n';
import { useEffect } from 'react';
import { uploadMediaBatch } from '../services/uploadMediaBatch';
import { removeMediaItem, moveMediaItem } from '../utils/pendingMedia';
import useAppStore from '../store/useAppStore';
import toast from 'react-hot-toast';

const newsReadOnly = chat => chat?.channel?.posting_policy === 'news' && chat.channel.can_post === false;

async function handleFile(file) {
  const state = useAppStore.getState();
  const {setPendingMedia, setIsUploading} = state;
  if (!file || !state.currentChat || state.currentChat.archived || state.currentChat.peer_active === false || newsReadOnly(state.currentChat) || state.isUploading || state.directDraftSends[state.currentChat.id]) return;
  const isCurrent = () => {
    const live = useAppStore.getState();
    return live.sessionVersion === state.sessionVersion && live.chatVersion === state.chatVersion;
  };
  setIsUploading(true);
  try {
    const media=await uploadMediaBatch(file,state.pendingMedia,isCurrent);
    if(isCurrent())setPendingMedia(media);
  } catch (e) {
    if (isCurrent()) toast.error(tr("Ошибка загрузки:") + " " + e.message);
  } finally {
    if (isCurrent()) setIsUploading(false);
  }
}


export function useMediaUpload() {
  const currentChat = useAppStore((s) => s.currentChat);
  const pendingMedia = useAppStore((s) => s.pendingMedia);
  const isUploading = useAppStore((s) => s.isUploading);
  function removePending(id) {
    const state=useAppStore.getState();
    if(state.isUploading)return;
    state.setPendingMedia(removeMediaItem(state.pendingMedia,id));
  }

  function reorderPending(id, delta) {
    const state=useAppStore.getState();
    if (!state.isUploading && !state.directDraftSends[state.currentChat?.id]) state.setPendingMedia(moveMediaItem(state.pendingMedia,id,delta));
  }

  useEffect(() => {
    function onPaste(e) {
      if (!currentChat || currentChat.archived || currentChat.peer_active === false || newsReadOnly(currentChat)) return;
      const items = e.clipboardData?.items;
      if (!items) return;
      if(e.defaultPrevented)return;
      const files=Array.from(items).filter(item=>item.type.startsWith('image/')).map(item=>item.getAsFile()).filter(Boolean);
      if(files.length){e.preventDefault();handleFile(files);}

    }
    document.addEventListener('paste', onPaste);
    return () => document.removeEventListener('paste', onPaste);
  }, [currentChat]);

  return { pendingMedia, isUploading, handleFile, removePending, reorderPending };
}
