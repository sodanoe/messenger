import { tr } from '../../i18n';
import styles from './AdminInvitesPanel.module.css';

const STATUS_LABELS = {active:'Активен', expired:'Истекло', revoked:'Отозвано', blocked:'Адрес запрещён'};

export function IntegrationExpiry({value, onChange}) {
  return <label>{tr('Срок действия')}
    <select value={value} onChange={e => onChange(Number(e.target.value))}>
      {[7, 30, 90, 365].map(days => <option key={days} value={days}>{tr('{} дней', days)}</option>)}
    </select>
  </label>;
}

export function IntegrationStatus({status}) {
  return <span className={styles.status} data-status={status}>{tr(STATUS_LABELS[status] || status)}</span>;
}
