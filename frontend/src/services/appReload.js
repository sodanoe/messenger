import toast from 'react-hot-toast';
import { tr } from '../i18n';
import useAppStore from '../store/useAppStore';
import { draftStorage } from '../utils/draftStorage';
import { freshPageUrl, hasActiveComposerWork, hasUnsavedComposerWork } from '../utils/buildUpdate';
import { currentBuild } from '../utils/currentBuild';

export function requestApplicationReload(target = currentBuild) {
  const state = useAppStore.getState();
  if (hasActiveComposerWork(state)) {
    toast(tr("Дождитесь завершения отправки или загрузки"));
    return;
  }
  if (hasUnsavedComposerWork(state, draftStorage.flush()) && !window.confirm(tr("Несохранённый текст, вложения или неотправленные сообщения могут потеряться при обновлении. Продолжить?"))) return;
  window.location.replace(freshPageUrl(window.location.href, target));
}
