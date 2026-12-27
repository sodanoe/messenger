import { totpError } from '../../services/totp';
import useTotpStepUp from '../../hooks/useTotpStepUp';
import { StepUpField } from '../TotpFields';
import { useEffect, useState } from 'react';
import { tr } from '../../i18n';
import { api } from '../../services/api';
import { fmtDateTime } from '../../utils/format';
import IntegrationSecret from './IntegrationSecret';
import styles from './Sidebar.module.css';

const errors = {
  'Incorrect current password': 'Неверный текущий пароль',
  'Personal recovery is not available for this account': 'Для этого аккаунта восстановление недоступно',
  'Password recovery is temporarily unavailable': 'Восстановление пароля временно недоступно',
  'Too many requests': 'Слишком много попыток. Повторите позже.',
};

export default function PersonalRecoveryPanel() {
  const factor=useTotpStepUp();
  const [status, setStatus] = useState(null);
  const [password, setPassword] = useState('');
  const [codes, setCodes] = useState([]);
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState('');
  const [reload, setReload] = useState(0);

  useEffect(() => {
    const controller = new AbortController();
    api('/auth/recovery-codes', 'GET', null, true, controller.signal).then(result => {
      if (!controller.signal.aborted) { setStatus(result); setError(''); }
    }).catch(err => {
      if (!controller.signal.aborted) setError(tr(errors[err.message] || err.message));
    });
    return () => controller.abort();
  }, [reload]);

  useEffect(() => {
    // Refresh metadata, but never disclose a previously shown secret again.
    const refresh = () => setReload(value => value + 1);
    window.addEventListener('focus', refresh);
    return () => window.removeEventListener('focus', refresh);
  }, []);

  async function manage(generate) {
    if (busy || !password || !factor.ready) return;
    if (status?.count && !window.confirm(tr(generate ? "Заменить все старые коды восстановления пароля?" : "Отозвать все коды восстановления пароля?"))) return;
    setBusy(true);
    setError('');
    try {
      const result = await api('/auth/recovery-codes', generate ? 'POST' : 'DELETE', {password,...factor.body()},false);
      setStatus({count:result.count, expires_at:result.expires_at});
      setCodes(result.codes || []);
    } catch (err) {
      setError(factor.status===true&&[401,403,429].includes(err.status)?tr(totpError(err)):tr(errors[err.message] || err.message));
    } finally { setPassword(''); factor.clear();setBusy(false); }
  }

  return <section className={`${styles.personalRecovery} ${styles.securitySubSection}`} aria-label={tr("Коды восстановления пароля")} aria-busy={(!status&&!error)||(Boolean(status)&&factor.status===null)}>
    <h4 className={styles.securitySectionTitle}>{tr("Коды восстановления пароля")}</h4>
    <p className={styles.fieldHint}>{tr("Сохраните коды вне мессенджера, чтобы восстановить пароль без администратора. После использования любого кода весь набор отзывается.")}</p>
    {status && <small>{status.count ? tr("Действительных кодов: {}", status.count) : tr("Нет действительных резервных кодов")}</small>}
    {status?.expires_at && <small>{tr("Действуют до: {}", fmtDateTime(status.expires_at))}</small>}
    {error && <p role="alert" className={styles.fieldHint}>{error}</p>}
    {!status ? <button className={styles.permissionBtn} type="button" onClick={()=>setReload(value=>value+1)}>{tr("Обновить")}</button> :
      codes.length ? <IntegrationSecret secret={codes.join('\n')} title="Сохраните коды восстановления пароля сейчас"
        hint="Коды показываются только один раз. Не пересылайте их в чат; храните в надёжном месте вне приложения."
        onClear={()=>setCodes([])} /> :
      <form className={styles.personalRecovery} onSubmit={event=>{event.preventDefault();manage(true);}}>
        <label className={styles.fieldLabel}>{tr("Текущий пароль для кодов восстановления пароля")}
          <input className={styles.fieldInput} type="password" autoComplete="current-password" value={password}
            onChange={event=>setPassword(event.target.value)} maxLength={128} required disabled={busy}/>
        </label>
        <StepUpField factor={factor} busy={busy}/>
        <button className={styles.saveBtn} type="submit" disabled={!password || busy || !factor.ready}>{tr(status.count ? "Заменить коды восстановления пароля" : "Создать коды восстановления пароля")}</button>
        {!!status.count && <button className={styles.permissionBtn} type="button" disabled={!password || busy || !factor.ready}
          onClick={()=>manage(false)}>{tr("Отозвать коды восстановления пароля")}</button>}
      </form>}
  </section>;
}
