import { totpError } from '../../services/totp';
import useTotpStepUp from '../../hooks/useTotpStepUp';
import { StepUpField } from '../TotpFields';
import { useEffect, useRef, useState } from 'react';
import { tr, useLanguage } from '../../i18n';
import useAppStore from '../../store/useAppStore';
import { api } from '../../services/api';
import { formatBinarySize } from '../../utils/format';
import styles from './AdminInvitesPanel.module.css';

const actionNames = {
  quarantine:'Поместить потеряшки в карантин',
  restore:'Восстановить из карантина',
  purge:'Удалить старые файлы из карантина',
};
const descriptions = {
  quarantine:'Файлы без ссылок старше суток будут перенесены в обратимый карантин.',
  restore:'Файлы из выбранной порции карантина вернутся на прежние пути без перезаписи.',
  purge:'Удаление необратимо: только файлы без ссылок, проведшие в карантине не менее 7 дней.',
};
const results = {
  protected:'Защищены ссылками или сроком хранения',
  changed:'Изменились или уже отсутствуют',
  conflicts:'Конфликт существующего файла',
  unsupported:'Файловая система не поддерживает безопасный перенос',
  errors:'Ошибки',
  needs_reconciliation:'Требуется сверка результата',
  unprocessed:'Не обработаны в пределах безопасного лимита',
};

export default function AdminMediaMaintenance() {
  const language = useLanguage();
  const canManage = useAppStore(s=>Boolean(s.me?.can_manage_roles));
  const mounted = useRef(true);
  const working = useRef(false);
  const previewAbort = useRef(null);
  const [busy,setBusy] = useState(false);
  const [preview,setPreview] = useState(null);
  const factor=useTotpStepUp(Boolean(preview?.ticket));
  const [password,setPassword] = useState('');
  const [purgeConfirmed,setPurgeConfirmed] = useState(false);
  const [result,setResult] = useState(null);
  const [error,setError] = useState('');

  useEffect(()=>{
    mounted.current = true;
    return ()=>{
      mounted.current = false;
      previewAbort.current?.abort();
      // Execution is deliberately not aborted/retried on navigation. The
      // server must finish its locked filesystem batch even if we leave.
    };
  },[]);
  if (!canManage) return null;

  function resetPreview() {
    setPreview(null);setPassword('');factor.clear();setPurgeConfirmed(false);
  }
  async function prepare(action) {
    if (working.current) return;
    working.current=true;setBusy(true);setError('');setResult(null);resetPreview();
    const controller=new AbortController();
    previewAbort.current = controller;
    try {
      const data=await api('/admin/storage/orphan-preview','POST',{action},true,controller.signal);
      if (mounted.current && !controller.signal.aborted) setPreview(data);
    } catch (err) {
      if (mounted.current && !controller.signal.aborted) setError(err.message);
    } finally {
      working.current=false;
      if (mounted.current && !controller.signal.aborted) setBusy(false);
    }
  }

  async function execute(event) {
    event.preventDefault();
    if (working.current || !preview?.ticket || !password || !factor.ready || (preview.action==='purge' && !purgeConfirmed)) return;
    working.current=true;setBusy(true);setError('');setResult(null);
    const body={action:preview.action,ticket:preview.ticket,confirm:true,password,...factor.body()};
    setPassword('');factor.clear();setPurgeConfirmed(false);
    try {
      const data=await api('/admin/storage/orphan-execute','POST',body,false);
      if (!mounted.current) return;
      resetPreview();setResult(data);
    } catch (err) {
      if (!mounted.current) return;
      // Bad password or pre-consume busy lock can retry explicitly; other
      // errors may have consumed the ticket or changed files. Never auto-retry.
      if (err.status===400) setError(tr('Неверный текущий пароль'));
      else if (factor.status===true&&[401,403,429].includes(err.status)) setError(tr(totpError(err)));
      else if (err.status===409) setError(tr('Хранилище занято, попробуйте ещё раз'));
      else {
        resetPreview();
        setError(err.status===410 ? tr('Предпросмотр устарел. Повторите проверку.')
          : tr('Результат не подтверждён. Проверьте отчёт перед новым действием.'));
      }
    } finally {
      working.current=false;
      if (mounted.current) setBusy(false);
    }
  }

  return <article className={styles.card} aria-label={tr('Управление карантином')}>
    <strong>{tr('Управление карантином')}</strong>
    <small>{tr('Доступно только основному администратору. Сначала предпросмотр, затем подтверждение паролем. TTL живых сообщений не изменяется.')}</small>
    {Object.entries(actionNames).map(([action,label])=><button type="button" key={action}
      disabled={busy} className={action==='purge'?styles.danger:undefined} onClick={()=>prepare(action)}>{tr(label)}</button>)}
    {error && <p role="alert">{error}</p>}
    {preview && <section className={styles.card} aria-label={tr('Предпросмотр действия')}>
      <strong>{tr(actionNames[preview.action])}</strong>
      <small>{tr(descriptions[preview.action])}</small>
      <span>{tr('Выбрано файлов')}: {preview.count} ({formatBinarySize(preview.bytes,language)})</span>
      {preview.partial && <small>{tr('Проверена только ограниченная порция. Остальные файлы не затрагиваются.')}</small>}
      {preview.ticket ? <form className={styles.botForm} onSubmit={execute}>
        <small>{tr('Предпросмотр действует {} с.',preview.expires_in)}</small>
        <label>{tr('Текущий пароль')}
          <input type="password" autoComplete="current-password" required className={styles.search}
            maxLength={72} value={password} onChange={event=>setPassword(event.target.value)} disabled={busy}/>
        </label>
        <StepUpField factor={factor} busy={busy}/>
        {preview.action==='purge' && <label>
          <input type="checkbox" checked={purgeConfirmed} disabled={busy}
            onChange={event=>setPurgeConfirmed(event.target.checked)} required/>
          {tr('Понимаю, что удаление необратимо')}
        </label>}
        <div className={styles.actions}>
          <button type="submit" disabled={busy || !password || !factor.ready || (preview.action==='purge'&&!purgeConfirmed)}
            className={preview.action==='purge'?styles.danger:undefined}>{tr('Подтвердить действие')}</button>
          <button type="button" disabled={busy} onClick={resetPreview}>{tr('Отмена')}</button>
        </div>
      </form> : <small>{preview.partial ? tr('В проверенной порции кандидаты не найдены.') : tr('Подходящих файлов нет.')}</small>}
    </section>}
    {result && <section className={styles.card} aria-label={tr('Результат действия')}>
      <strong>{tr(actionNames[result.action])}</strong>
      <span>{tr('Обработано файлов')}: {result.processed} ({formatBinarySize(result.processed_bytes,language)})</span>
      {Object.entries(results).map(([key,label])=>result[key]>0 && <span key={key}>{tr(label)}: {result[key]}</span>)}
      {result.needs_reconciliation>0 && <p role="alert">{tr('Часть результата требует сверки. Не повторяйте действие автоматически.')}</p>}
      {result.partial && <small>{tr('Не все файлы обработаны или порция ограничена. Запросите новый отчёт.')}</small>}
      <small>{tr('Идентификатор операции: {}',result.operation_id)}</small>
    </section>}
  </article>;
}
