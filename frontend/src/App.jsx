import { languageKey, setLanguage, tr, useLanguage } from './i18n';
import toast, { Toaster } from 'react-hot-toast';
import { useEffect } from 'react';
import { draftStorage } from './utils/draftStorage';
import { openNotificationTarget, serviceWorkerNotificationTarget } from './utils/notificationTarget';
import LoginPage from './pages/LoginPage/LoginPage';
import ChatPage from './pages/ChatPage/ChatPage';
import useAppStore from './store/useAppStore';
import { fetchMe } from './services/auth';
import { clearRetiredLayoutPreference } from './utils/interfacePreferences';

export default function App() {
  const language = useLanguage();
  useEffect(() => {
    // The compact layout is now the only interface. Drop the obsolete choice
    // without touching the color theme, auth or other local preferences.
    clearRetiredLayoutPreference();
  }, []);
  useEffect(() => { document.documentElement.lang = language; }, [language]);
  const token = useAppStore(s => s.token);
  const { setMe, logout } = useAppStore.getState();
  const sessionVersion = useAppStore(s => s.sessionVersion);

  useEffect(() => {
    let warned = false;
    function storageError() {
      if (warned) return;
      warned = true;
      toast.error(tr("Не удалось сохранить черновик на устройстве. Текст доступен до закрытия страницы."));
    }
    const flush = () => draftStorage.flush();
    const onVisibility = () => { if (document.visibilityState === 'hidden') flush(); };
    window.addEventListener('msng:draft-storage-error',storageError);
    window.addEventListener('pagehide',flush);
    document.addEventListener('visibilitychange',onVisibility);
    return () => {
      window.removeEventListener('msng:draft-storage-error',storageError);
      window.removeEventListener('pagehide',flush);
      document.removeEventListener('visibilitychange',onVisibility);
    };
  }, [sessionVersion]);

  useEffect(() => {
    const worker = navigator.serviceWorker;
    if (!worker?.addEventListener) return;
    function onNotification(event) {
      const target = serviceWorkerNotificationTarget(event);
      if (target && openNotificationTarget(target)) event.ports?.[0]?.postMessage({accepted:true});
    }
    worker.addEventListener('message',onNotification);
    return () => worker.removeEventListener('message',onNotification);
  }, []);

  useEffect(() => {
    function onStorage(event) {
      if (event.key === languageKey || event.key === null) setLanguage(event.newValue, false);
      if (event.key === 'msng_token' || event.key === null) {
        useAppStore.getState().invalidateAuthAttempt();
        useAppStore.getState().syncSession();
      }
    }
    window.addEventListener('storage', onStorage);
    return () => window.removeEventListener('storage', onStorage);
  }, []);

  useEffect(() => {
    if (!token) return;
    let active = true;
    fetchMe()
      .then((me) => { if (active) setMe(me); })
      .catch((error) => { if (active && error.status === 401) logout(); });
    return () => { active = false; };
  }, [token, setMe, logout]);

  return (
    <>
      <Toaster position="bottom-center" />
      {token ? <ChatPage /> : <LoginPage />}
    </>
  );
}
