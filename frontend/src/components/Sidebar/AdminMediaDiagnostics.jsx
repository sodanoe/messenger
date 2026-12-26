import { useEffect, useRef, useState } from 'react';
import { tr, useLanguage } from '../../i18n';
import { api } from '../../services/api';
import { fmtDateTime, formatBinarySize } from '../../utils/format';
import styles from './AdminInvitesPanel.module.css';

export default function AdminMediaDiagnostics() {
  const language = useLanguage();
  const controller = useRef(null);
  const [report,setReport] = useState(null);
  const [busy,setBusy] = useState(false);
  const [error,setError] = useState('');
  useEffect(()=>()=>controller.current?.abort(),[]);

  async function scan() {
    if (busy) return;
    controller.current?.abort();
    const active = new AbortController();
    controller.current = active;
    setBusy(true);setError('');setReport(null);
    try {
      const result = await api('/admin/storage/orphan-report','GET',null,true,active.signal);
      if (!active.signal.aborted) setReport(result);
    } catch (err) {
      if (!active.signal.aborted) setError(err.message);
    } finally {
      if (!active.signal.aborted) setBusy(false);
    }
  }

  return <article className={styles.card} aria-label={tr('Диагностика медиа')}>
    <strong>{tr('Диагностика медиа')}</strong>
    <small>{tr('Отчёт только читает данные. Живые ссылки защищены; имена файлов и личные данные скрыты.')}</small>
    <button type="button" disabled={busy} onClick={scan}>{busy ? tr('Проверка…') : tr('Проверить потерянные файлы')}</button>
    {error && <p role="alert">{error}</p>}
    {report && <>
      {report.partial && <p role="status">{tr('Частичный отчёт: достигнут безопасный предел обхода или файлы изменились. Для полного отчёта используйте CLI.')}</p>}
      <span>{tr('Просмотрено записей файловой системы')}: {report.scanned_entries}</span>
      <span>{tr('Потерянные файлы')}: {report.orphan_files} ({formatBinarySize(report.orphan_bytes,language)})</span>
      <span>{tr('В карантине')}: {report.quarantine_files} ({formatBinarySize(report.quarantine_bytes,language)})</span>
      <span>{tr('Кандидаты на удаление из карантина')}: {report.purge_eligible_files} ({formatBinarySize(report.purge_eligible_bytes,language)})</span>
      <span>{tr('В карантине с действующей ссылкой')}: {report.quarantine_referenced_files} ({formatBinarySize(report.quarantine_referenced_bytes,language)})</span>
      <strong>{tr('Срок хранения (отдельно)')}</strong>
      <span>{tr('Брошенные и удалённые вложения к очистке')}: {report.inactive_eligible_count} ({formatBinarySize(report.inactive_eligible_logical_bytes,language)})</span>
      <span>{tr('Старые прикреплённые вложения по TTL')}: {report.expired_live_count} ({formatBinarySize(report.expired_live_logical_bytes,language)})</span>
      <small>{tr('Объём по TTL логический: несколько вложений могут ссылаться на один физический файл.')}</small>
      <small>{tr('Измерено: {}',fmtDateTime(report.sampled_at))}</small>
    </>}
  </article>;
}
