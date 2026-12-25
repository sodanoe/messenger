import { languageKey, setLanguage, useLanguage } from './i18n';
import { Toaster } from 'react-hot-toast';
import { useEffect } from 'react';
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

  useEffect(() => {
    function onStorage(event) {
      if (event.key === languageKey || event.key === null) setLanguage(event.newValue, false);
      if (event.key === 'msng_token' || event.key === null) useAppStore.getState().syncSession();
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
