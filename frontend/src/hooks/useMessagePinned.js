import { getMessagePinned, setMessagePinned } from '../services/pinnedMessages';
import useAppStore from '../store/useAppStore';
import { useMessageFlag } from './useMessageFlag';

export function useMessagePinned(chatId,messageId,openNonce) {
  const revision = useAppStore(s => openNonce != null ? s.pinRevision : 0);
  return useMessageFlag({chatId,messageId,openNonce,revision,field:'pinned',getState:getMessagePinned,changeState:setMessagePinned,
    icons:['⚑','⚐'], labels:{add:'Закрепить сообщение',remove:'Открепить сообщение',
      added:'Сообщение закреплено',removed:'Сообщение откреплено',error:'Не удалось проверить закрепление'}});
}
