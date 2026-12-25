import { useEffect, useState } from 'react';
import useAppStore from '../store/useAppStore';
import { tr } from '../i18n';
import toast from 'react-hot-toast';

// Context menu state is fetched only while open. A menu nonce and a
// revision prevent a stale preference from overwriting someone else's update.
export function useMessageFlag({chatId,messageId,openNonce,revision,field,getState,changeState,labels,icons}) {
  const [result, setResult] = useState(null);
  const key = openNonce == null ? null : `${chatId}:${messageId}:${openNonce}:${revision}`;
  const value = result?.key === key ? result.value : null;
  const failed = result?.key === key && result.failed;
  const allowed = result?.key === key && result.allowed;
  useEffect(() => {
    if (!key || !chatId || !messageId) return;
    const controller = new AbortController();
    getState(chatId, messageId, controller.signal).then(response => {
      if (!controller.signal.aborted) setResult({key,value:Boolean(response[field]),allowed:response.can_modify !== false});
    }).catch(() => { if (!controller.signal.aborted) setResult({key,value:null,failed:true}); });
    return () => controller.abort();
  }, [chatId, messageId, key, field, getState]);
  return {
    key:field,
    icon: value === true ? icons[1] : icons[0],
    label: failed ? tr(labels.error) : value === true ? tr(labels.remove) : tr(labels.add),
    disabled: value == null || !allowed,
    run: async () => {
      if (value == null || !allowed) return;
      const {sessionVersion} = useAppStore.getState();
      try {
        await changeState(chatId, messageId, !value);
        if (useAppStore.getState().sessionVersion === sessionVersion) toast.success(tr(value ? labels.removed : labels.added));
      } catch (error) {
        if (useAppStore.getState().sessionVersion === sessionVersion) toast.error(error.message);
      }
    },
  };
}
