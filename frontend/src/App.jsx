import { languageKey, setLanguage, useLanguage } from './i18n';
import { Toaster } from 'react-hot-toast';
import { useEffect, useLayoutEffect } from 'react';
import { INTERFACE_STYLE_KEY, useInterfaceStyle } from './store/interfaceStyle';
import LoginPage from './pages/LoginPage/LoginPage';
import ChatPage from './pages/ChatPage/ChatPage';
import useAppStore from './store/useAppStore';
import { fetchMe } from './services/auth';

export default function App() {
  const language = useLanguage();
  const mode = useInterfaceStyle(s => s.mode);
  useLayoutEffect(() => {
    if (mode === 'workspace') document.documentElement.dataset.interfaceStyle = mode;
    else delete document.documentElement.dataset.interfaceStyle;
  }, [mode]);
  useEffect(() => { document.documentElement.lang = language; }, [language]);
  const token = useAppStore(s => s.token);
  const { setMe, logout } = useAppStore.getState();

  useEffect(() => {
    function onStorage(event) {
      if (event.key === INTERFACE_STYLE_KEY || event.key === null) useInterfaceStyle.getState().setMode(event.newValue, false);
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
