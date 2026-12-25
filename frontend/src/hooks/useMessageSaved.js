import { useEffect, useState } from 'react';
import { getMessageSaved, setMessageSaved } from '../services/savedMessages';
import useAppStore from '../store/useAppStore';
import { tr } from '../i18n';
import toast from 'react-hot-toast';

// Read the current personal preference only when the context menu opens.
// No per-message fetch while rendering long chat histories, and stale menu
// state cannot silently overwrite a save from another device.
export function useMessageSaved(chatId, messageId, openNonce) {
  const revision = useAppStore(s => openNonce != null ? s.savedInboxRevision : 0);
  const [result, setResult] = useState(null);
  const key = openNonce == null ? null : `${chatId}:${messageId}:${openNonce}:${revision}`;
  const value = result?.key === key ? result.saved : null;
  const failed = result?.key === key && result.failed;
  useEffect(() => {
    if (!key || !chatId || !messageId) return;
    const controller = new AbortController();
    getMessageSaved(chatId, messageId, controller.signal).then(response => {
      if (!controller.signal.aborted) setResult({key, saved:Boolean(response.saved)});
    }).catch(() => { if (!controller.signal.aborted) setResult({key, saved:null, failed:true}); });
    return () => controller.abort();
  }, [chatId, messageId, key]);

  return {
    key:'save',
    icon: value === true ? '★' : '☆',
    label: failed ? tr("Не удалось проверить сохранение")
      : value === true ? tr("Убрать из сохранённых") : tr("Сохранить сообщение"),
    disabled: value == null,
    run: async () => {
      if (value == null) return;
      const {sessionVersion} = useAppStore.getState();
      try {
        await setMessageSaved(chatId, messageId, !value);
        if (useAppStore.getState().sessionVersion === sessionVersion) {
          toast.success(tr(value ? "Убрано из сохранённых" : "Сообщение сохранено"));
        }
      } catch (error) {
        if (useAppStore.getState().sessionVersion === sessionVersion) toast.error(error.message);
      }
    },
  };
}
