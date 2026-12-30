import { tr } from '../../i18n';
import brand from '../../branding.json';
import BuildVersion from '../../components/BuildVersion';
import ForgotPasswordForm from './ForgotPasswordForm';
import { useEffect, useRef, useState } from 'react';
import { loginResult, captureLoginAttempt, loginAttemptCurrent, acceptLogin, cancelLoginResult, withCredentialCommit } from '../../services/totp';
import TotpLogin from './TotpLogin';
import { login, register } from '../../services/auth';
import useAppStore from '../../store/useAppStore';
import { useNotificationPermission } from '../../hooks/useNotifications';
import styles from './LoginPage.module.css';
import { newPasswordError, NEW_PASSWORD_POLICY } from '../../utils/passwordPolicy';

export default function LoginPage() {
  const [tab, setTab] = useState('login');
  const [loading, setLoading] = useState(false);
  const [error, setError] = useState('');
  const [notice, setNotice] = useState('');
  const [ticket,setTicket]=useState(null);
  const [lUser,setLUser]=useState('');
  const [lPass,setLPass]=useState('');
  const request=useRef(null);
  const live=useRef(true);
  const committing=useRef(false);
  useEffect(()=>{live.current=true;return()=>{live.current=false;};},[]);
  const current=c=>live.current&&request.current===c&&loginAttemptCurrent(c.attempt);
  // Observe storage changes even when this tab's store token is null.
  useEffect(()=>{
    const invalidate=()=>{
      if(committing.current)return;
      if(ticket&&!loginAttemptCurrent(ticket.attempt)){
        cancelLoginResult({status:202,data:ticket.data});
        setTicket(null);setLPass('');setError(tr('Сессия изменилась'));
      }
      if(request.current&&!loginAttemptCurrent(request.current.attempt)){
        request.current=null;setLoading(false);setLPass('');setError(tr('Сессия изменилась'));
      }
    };
    return useAppStore.subscribe(invalidate);
  },[ticket]);




  const [rUser, setRUser] = useState('');
  const [rPass, setRPass] = useState('');
  const [rInvite, setRInvite] = useState('');

  const { requestPermission } = useNotificationPermission();

  async function onAuthSuccess(response,attempt) {
    committing.current=true;
    try {if(acceptLogin(attempt,response)){requestPermission();return true;}}
    finally {committing.current=false;}
    await cancelLoginResult(response);return false;
  }

  async function doLogin() {
    if (!lUser || !lPass) return setError(tr("Заполни все поля"));
    if(request.current)return;
    const c=new AbortController();c.attempt=captureLoginAttempt();
    if(!loginAttemptCurrent(c.attempt)){setError(tr('Сессия изменилась'));return;}
    request.current=c;
    setError('');
    setLoading(true);
    try {
      const password=lPass;setLPass('');
      await withCredentialCommit(c.attempt,async()=>{
      const r = await login(lUser,password,AbortSignal.timeout(20000));
      if(!current(c)){await cancelLoginResult(r);return;}
      if(loginResult(r)==='challenge')setTicket({data:r.data,attempt:c.attempt});
      else if(loginResult(r)==='session')await onAuthSuccess(r,c.attempt);
      else {await cancelLoginResult(r);if(current(c))setError(tr('Неожиданный ответ сервера. Начните вход заново.'));}
      });
    } catch (e) {
      if(current(c))setError(tr(e.message==='Invalid credentials'?'Неверный логин или пароль':e.status===429?'Слишком много попыток. Повторите позже.':e.status===409?'В другой вкладке выполняется вход. Повторите позже.':'Не удалось выполнить вход. Попробуйте позже.'));
    } finally {
      if(request.current===c){request.current=null;if(live.current)setLoading(false);}
    }
  }

  async function doRegister() {
    if (!rUser || !rPass || !rInvite) return setError(tr("Заполни все поля"));
    const policyError = newPasswordError(rPass);
    if (policyError) return setError(tr(policyError));
    if(request.current)return;
    const c=new AbortController();c.attempt=captureLoginAttempt();
    if(!loginAttemptCurrent(c.attempt)){setError(tr('Сессия изменилась'));return;}
    request.current=c;
    setError('');
    setLoading(true);
    try {
      await withCredentialCommit(c.attempt,async()=>{
      const r = await register(rUser,rPass,rInvite,AbortSignal.timeout(20000));
      if(!current(c)){await cancelLoginResult(r);return;}
      if(loginResult(r)==='session')await onAuthSuccess(r,c.attempt);
      else {await cancelLoginResult(r);if(current(c))setError(tr('Неожиданный ответ сервера. Начните вход заново.'));}
      });
    } catch (e) {
      if(current(c))setError(tr(e.message));
    } finally {
      if(request.current===c){request.current=null;if(live.current)setLoading(false);}
    }
  }

  if(ticket)return <main className={styles.screen}><div className={styles.logo}>{brand.wordmark}</div>
    <TotpLogin ticket={ticket.data} attempt={ticket.attempt} onSuccess={onAuthSuccess} onRestart={message=>{setTicket(null);setError('');setNotice(message);}}/>
    <BuildVersion/>
  </main>;
  return (
    <main className={styles.screen}>
      <div className={styles.logo}>{brand.wordmark}</div>

      {tab !== 'reset' && <div className={styles.tabs}>
        <button
          className={`${styles.tab} ${tab === 'login' ? styles.active : ''}`}
          disabled={loading} onClick={() => { setTab('login'); setError(''); setNotice(''); }}
        >
          {tr("Вход")}
        </button>
        <button
          className={`${styles.tab} ${tab === 'register' ? styles.active : ''}`}
          disabled={loading} onClick={() => { setTab('register'); setError(''); setNotice(''); }}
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
            <p className={styles.recoveryHint}>{tr(NEW_PASSWORD_POLICY)}</p>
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
    </main>
  );
}