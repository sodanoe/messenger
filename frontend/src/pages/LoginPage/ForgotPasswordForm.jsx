import { useState } from 'react';
import { tr } from '../../i18n';
import { resetPassword } from '../../services/auth';
import styles from './LoginPage.module.css';
import { newPasswordError, NEW_PASSWORD_POLICY } from '../../utils/passwordPolicy';

const errors = {
  'Invalid or expired recovery code': 'Неверный или истёкший код восстановления',
  'Password recovery is temporarily unavailable': 'Восстановление пароля временно недоступно',
  'Too many requests': 'Слишком много попыток. Повторите позже.',
};

export default function ForgotPasswordForm({onCancel,onRecovered}) {
  const [username,setUsername] = useState('');
  const [code,setCode] = useState('');
  const [password,setPassword] = useState('');
  const [confirmPassword,setConfirmPassword] = useState('');
  const [loading,setLoading] = useState(false);
  const [error,setError] = useState('');

  async function submit(event) {
    event.preventDefault();
    if (loading) return;
    if (!username || !code.trim() || !password) return setError(tr("Заполни все поля"));
    const policyError = newPasswordError(password);
    if (policyError) return setError(tr(policyError));
    if (password !== confirmPassword) return setError(tr("Пароли не совпадают"));
    setError('');
    setLoading(true);
    try {
      await resetPassword(username,code.trim(),password);
      onRecovered(username);
    } catch (e) {
      setError(tr(errors[e.message] || e.message));
    } finally { setLoading(false); }
  }

  return <form className={styles.form} onSubmit={submit}>
    <h2 className={styles.recoveryTitle}>{tr("Восстановление пароля")}</h2>
    <p className={styles.recoveryHint}>{tr("Введите личный резервный код или запросите одноразовый код у основного администратора. После смены пароля старые сеансы завершатся.")}</p>
    <div className={styles.field}>
      <label htmlFor="reset-username">{tr("Логин")}</label>
      <input id="reset-username" value={username} maxLength={64} autoComplete="username"
        onChange={event=>setUsername(event.target.value)} required disabled={loading}/>
    </div>
    <div className={styles.field}>
      <label htmlFor="reset-code">{tr("Код восстановления")}</label>
      <input id="reset-code" type="password" value={code} autoComplete="one-time-code" spellCheck={false} maxLength={128}
        onChange={event=>setCode(event.target.value)} required disabled={loading}/>
    </div>
    <div className={styles.field}>
      <label htmlFor="reset-password">{tr("Новый пароль")}</label>
      <input id="reset-password" type="password" value={password} autoComplete="new-password"
        onChange={event=>setPassword(event.target.value)} required disabled={loading}/>
      <p className={styles.recoveryHint}>{tr(NEW_PASSWORD_POLICY)}</p>
    </div>
    <div className={styles.field}>
      <label htmlFor="reset-confirm">{tr("Повторите пароль")}</label>
      <input id="reset-confirm" type="password" value={confirmPassword} autoComplete="new-password"
        onChange={event=>setConfirmPassword(event.target.value)} required disabled={loading}/>
    </div>
    {error && <p role="alert" className={styles.error}>{error}</p>}
    <button className={styles.btn} type="submit" disabled={loading}>{tr("Сменить пароль")}</button>
    <button className={styles.textButton} type="button" disabled={loading} onClick={onCancel}>{tr("Вернуться ко входу")}</button>
  </form>;
}
