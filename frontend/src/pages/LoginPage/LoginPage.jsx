import { tr } from '../../i18n';
import brand from '../../branding.json';
import { draftStorage } from '../../utils/draftStorage';
import BuildVersion from '../../components/BuildVersion';
import ForgotPasswordForm from './ForgotPasswordForm';
import { useState } from 'react';
import { login, register } from '../../services/auth';
import useAppStore from '../../store/useAppStore';
import { useNotificationPermission } from '../../hooks/useNotifications';
import styles from './LoginPage.module.css';

export default function LoginPage() {
  const [tab, setTab] = useState('login');
  const [loading, setLoading] = useState(false);
  const [error, setError] = useState('');
  const [notice, setNotice] = useState('');

  const [lUser, setLUser] = useState('');
  const [lPass, setLPass] = useState('');

  const [rUser, setRUser] = useState('');
  const [rPass, setRPass] = useState('');
  const [rInvite, setRInvite] = useState('');

  const { setToken } = useAppStore.getState();
  const { requestPermission } = useNotificationPermission();

  async function onAuthSuccess(accessToken) {
    // Explicit login starts a fresh local session, unlike a page reload or
    // access-token refresh. Block any queued drafts from the old session.
    draftStorage.purgeStored();
    setToken(accessToken);
    requestPermission();
    // Чаты загрузит Sidebar сам после монтирования
  }

  async function doLogin() {
    if (!lUser || !lPass) return setError(tr("Заполни все поля"));
    setError('');
    setLoading(true);
    try {
      const r = await login(lUser, lPass);
      await onAuthSuccess(r.access_token);
    } catch (e) {
      setError(e.message);
    } finally {
      setLoading(false);
    }
  }

  async function doRegister() {
    if (!rUser || !rPass || !rInvite) return setError(tr("Заполни все поля"));
    setError('');
    setLoading(true);
    try {
      const r = await register(rUser, rPass, rInvite);
      await onAuthSuccess(r.access_token);
    } catch (e) {
      setError(e.message);
    } finally {
      setLoading(false);
    }
  }

  return (
    <div className={styles.screen}>
      <div className={styles.logo}>{brand.wordmark}</div>

      {tab !== 'reset' && <div className={styles.tabs}>
        <button
          className={`${styles.tab} ${tab === 'login' ? styles.active : ''}`}
          onClick={() => { setTab('login'); setError(''); setNotice(''); }}
        >
          {tr("Вход")}
        </button>
        <button
          className={`${styles.tab} ${tab === 'register' ? styles.active : ''}`}
          onClick={() => { setTab('register'); setError(''); setNotice(''); }}
        >
          {tr("Регистрация")}
        </button>
      </div>}

      {tab === 'login' && (
        <div className={styles.form}>
          <div className={styles.field}>
            <label>{tr("Логин")}</label>
            <input
              value={lUser}
              onChange={(e) => setLUser(e.target.value)}
              placeholder="admin"
              autoComplete="username"
            />
          </div>
          <div className={styles.field}>
            <label>{tr("Пароль")}</label>
            <input
              type="password"
              value={lPass}
              onChange={(e) => setLPass(e.target.value)}
              placeholder="••••••••"
              autoComplete="current-password"
              onKeyDown={(e) => e.key === 'Enter' && doLogin()}
            />
          </div>
          <button className={styles.btn} onClick={doLogin} disabled={loading}>
            {loading ? '…' : tr("Войти")}
          </button>
          <button type="button" className={styles.textButton} disabled={loading}
            onClick={()=>{setTab('reset');setError('');setNotice('');setLPass('');}}>{tr("Забыли пароль?")}</button>
          {notice && <p role="status" className={styles.success}>{notice}</p>}
        </div>
      )}

      {tab === 'reset' && <ForgotPasswordForm onCancel={()=>setTab('login')} onRecovered={username=>{
        setLUser(username);setLPass('');setError('');setTab('login');setNotice(tr("Пароль изменён. Войдите с новым паролем."));
      }}/>}
      {tab === 'register' && (
        <div className={styles.form}>
          <div className={styles.field}>
            <label>{tr("Логин")}</label>
            <input
              value={rUser}
              onChange={(e) => setRUser(e.target.value)}
              placeholder="username"
              autoComplete="username"
            />
          </div>
          <div className={styles.field}>
            <label>{tr("Пароль")}</label>
            <input
              type="password"
              value={rPass}
              onChange={(e) => setRPass(e.target.value)}
              placeholder="••••••••"
              autoComplete="new-password"
            />
          </div>
          <div className={styles.field}>
            <label>{tr("Код приглашения")}</label>
            <input
              value={rInvite}
              onChange={(e) => setRInvite(e.target.value)}
              placeholder={tr("Код от администратора")}
              autoComplete="off"
              onKeyDown={(e) => e.key === 'Enter' && doRegister()}
            />
          </div>
          <button className={styles.btn} onClick={doRegister} disabled={loading}>
            {loading ? '…' : tr("Зарегистрироваться")}
          </button>
        </div>
      )}

      {error && <div className={styles.error}>{error}</div>}
      <BuildVersion />
    </div>
  );
}