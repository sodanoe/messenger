import { tr } from '../i18n';
import { useId } from 'react';
import styles from './TotpFields.module.css';

export function FactorField({method,code,setMethod,setCode,busy=false,onlyTotp=false,autoFocus=false}) {
  const id=useId();
  return <div className={styles.fields}>
    {!onlyTotp && <label htmlFor={id+'-method'}>{tr('Способ подтверждения')}
      <select id={id+'-method'} value={method} disabled={busy} onChange={e=>setMethod(e.target.value)}>
        <option value="totp">{tr('Приложение-аутентификатор')}</option>
        <option value="backup">{tr('Резервный код 2FA')}</option>
      </select>
    </label>}
    <label htmlFor={id}>{tr(method==='backup'&&!onlyTotp?'Резервный код 2FA':'Код аутентификатора')}
      <input id={id} type="password" autoComplete="one-time-code" inputMode={method==='totp'||onlyTotp?'numeric':'text'} spellCheck={false}
        maxLength={method==='totp'||onlyTotp?6:128} value={code} disabled={busy}
        onChange={e=>setCode(e.target.value)} autoFocus={autoFocus} />
    </label>
  </div>;
}

export function StepUpField({factor,busy}) {
  if (factor.status===null) return <p role="status">{tr('Загрузка…')}</p>;
  if (factor.status==='error') return <button type="button" onClick={factor.reload}>{tr('Повторить проверку 2FA')}</button>;
  if (!factor.status) return null;
  return <><FactorField {...factor} busy={busy}/><small>{tr('Последний резервный код 2FA предназначен только для восстановления при входе.')}</small></>;
}

export function PendingCodes({pending,ack,setAck,busy}) {
  return <div className={styles.pending}>
    {pending.seed && <><p>{tr('Добавьте аккаунт вручную в приложение-аутентификатор: TOTP, SHA-1, 6 цифр, 30 секунд.')}</p>
      <p><code style={{overflowWrap:'anywhere',userSelect:'all'}}>{pending.seed}</code></p></>}
    <p>{tr('Сохраните новые резервные коды 2FA вне мессенджера. Они заработают только после подтверждения.')}</p>
    <ul style={{paddingInlineStart:'1.2em',overflowWrap:'anywhere',userSelect:'text'}}>{pending.backup_codes.map(code=><li key={code}><code>{code}</code></li>)}</ul>
    <label><input type="checkbox" checked={ack} disabled={busy} onChange={e=>setAck(e.target.checked)}/>{tr('Я сохранил новые резервные коды 2FA')}</label>
  </div>;
}
