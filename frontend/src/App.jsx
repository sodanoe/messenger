import { Toaster } from 'react-hot-toast';
import { useEffect } from 'react';
import LoginPage from './pages/LoginPage/LoginPage';
import ChatPage from './pages/ChatPage/ChatPage';
import useAppStore from './store/useAppStore';
import { fetchMe } from './services/auth';

export default function App() {
  const { token, setMe, logout } = useAppStore();

  useEffect(() => {
    function onStorage(event) {
      if (event.key === 'msng_token' && !event.newValue && useAppStore.getState().token) logout();
    }
    window.addEventListener('storage', onStorage);
    return () => window.removeEventListener('storage', onStorage);
  }, [logout]);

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
