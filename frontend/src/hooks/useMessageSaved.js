import { getMessageSaved, setMessageSaved } from '../services/savedMessages';
import useAppStore from '../store/useAppStore';
import { useMessageFlag } from './useMessageFlag';

export function useMessageSaved(chatId, messageId, openNonce) {
  const revision = useAppStore(s => openNonce != null ? s.savedInboxRevision : 0);
  return useMessageFlag({chatId,messageId,openNonce,revision,field:'saved',getState:getMessageSaved,changeState:setMessageSaved,
    icons:['☆','★'], labels:{add:'Сохранить сообщение',remove:'Убрать из сохранённых',
      added:'Сообщение сохранено',removed:'Убрано из сохранённых',error:'Не удалось проверить сохранение'}});
}
