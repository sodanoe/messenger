import {tr} from '../../i18n';
import toast from 'react-hot-toast';
import styles from './AdminInvitesPanel.module.css';

// Keep the raw credential exclusively in the mounted owner's local state.
// Neither browser storage nor URL is used; leaving or clearing closes it.
export default function IntegrationSecret({secret,onClear,title='Сохраните токен сейчас',hint='Полный токен показывается один раз. Не отправляйте его в чат и не сохраняйте в Git.'}) {
  if (!secret) return null;
  async function copy() {
    try {await navigator.clipboard.writeText(secret);toast.success(tr('Скопировано'));}
    catch {window.prompt(tr('Скопируй код:'),secret);}
  }
  return <article className={styles.card} role="status">
    <strong>{tr(title)}</strong>
    <small>{tr(hint)}</small>
    <code className={styles.secret}>{secret}</code>
    <div className={styles.actions}><button type="button" onClick={copy}>{tr('Скопировать код')}</button><button type="button" onClick={onClear}>{tr('Готово')}</button></div>
  </article>;
}
