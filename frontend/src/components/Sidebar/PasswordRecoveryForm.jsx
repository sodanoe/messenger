import { totpError } from '../../services/totp';
import useTotpStepUp from '../../hooks/useTotpStepUp';
import { StepUpField } from '../TotpFields';
import { useState } from 'react';
import { tr } from '../../i18n';
import { api } from '../../services/api';
import IntegrationSecret from './IntegrationSecret';
import styles from './AdminInvitesPanel.module.css';

const errors = {
  'Incorrect administrator password': 'Неверный пароль администратора',
  'Recovery is not available for this account': 'Для этого аккаунта восстановление недоступно',
  'Recovery is not available for administrators': 'Для администраторов этот способ восстановления недоступен',
  'Password recovery is temporarily unavailable': 'Восстановление пароля временно недоступно',
  'Too many requests': 'Слишком много попыток. Повторите позже.',
};

export default function PasswordRecoveryForm({user, onClose}) {
  const factor=useTotpStepUp();
  const [password, setPassword] = useState('');
  const [code, setCode] = useState('');
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState('');

  async function issue(event) {
    event.preventDefault();
    if (busy || !password || !factor.ready) return;
    setBusy(true);
    setError('');
    try {
      const result = await api(`/admin/users/${user.id}/password-reset`, 'POST', {admin_password:password,...factor.body()},false);
      setCode(result.code);
    } catch (e) {
      setError(factor.status===true&&[401,403,429].includes(e.status)?tr(totpError(e)):tr(errors[e.message] || e.message));
    } finally {
      setPassword('');factor.clear();
      setBusy(false);
    }
  }

  return <section className={styles.botForm} aria-label={tr("Восстановление пароля")}>
    <h3>{tr("Восстановление пароля")}: {user.username}</h3>
    <p className={styles.hint}>{tr("Одноразовый код действует 15 минут. Новая выдача отменяет предыдущий код. Все сеансы сотрудника завершатся после успешной смены пароля.")}</p>
    {code ? <IntegrationSecret secret={code} onClear={onClose} title="Сохраните код восстановления сейчас"
      hint="Передайте код сотруднику лично по проверенному каналу, не публикуйте его в общем чате. Код показывается один раз."/> :
      <form className={styles.recoveryForm} onSubmit={issue}>
        <label>{tr("Ваш пароль администратора")}
          <input type="password" className={styles.search} value={password} autoComplete="current-password"
            onChange={event => setPassword(event.target.value)} maxLength={128} required disabled={busy}/>
        </label>
        <StepUpField factor={factor} busy={busy}/>
        {error && <p role="alert" className={styles.empty}>{error}</p>}
        <div className={styles.actions}>
          <button type="button" disabled={busy} onClick={onClose}>{tr("Отмена")}</button>
          <button type="submit" disabled={busy || !password || !factor.ready}>{tr("Выдать код восстановления")}</button>
        </div>
      </form>}
  </section>;
}
