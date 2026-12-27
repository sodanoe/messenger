import { tr } from '../i18n';
import styles from './HistoryLoadEdge.module.css';

export default function HistoryLoadEdge({edgeRef,busy,error,onRetry}) {
  return <div ref={edgeRef} className={styles.edge} data-history-edge="" aria-busy={busy}>
    {busy?<span role="status">{tr('Загрузка…')}</span>:<>
      {error&&<span role="status">{tr('Не удалось загрузить историю')}</span>}
      <button type="button" className={styles.retry} onClick={onRetry}>
        {tr(error?'Повторить':'Показать предыдущие сообщения')}
      </button>
    </>}
  </div>;
}
