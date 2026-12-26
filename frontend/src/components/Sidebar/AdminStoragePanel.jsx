import { useEffect, useState } from 'react';
import { tr, useLanguage } from '../../i18n';
import { api } from '../../services/api';
import useAppStore from '../../store/useAppStore';
import { fmtDateTime } from '../../utils/format';
import toast from 'react-hot-toast';
import styles from './AdminInvitesPanel.module.css';

function formatBytes(bytes, language) {
  if (bytes == null) return tr('Недоступно');
  const scale = bytes >= 1024 ** 3 ? 1024 ** 3 : 1024 ** 2;
  const amount = new Intl.NumberFormat(language, {maximumFractionDigits:2}).format(bytes / scale);
  return amount + ' ' + (scale === 1024 ** 3 ? 'GiB' : 'MiB');
}

export default function AdminStoragePanel() {
  const language = useLanguage();
  const canManage = useAppStore(s=>Boolean(s.me?.can_manage_roles));
  const [overview,setOverview] = useState(null);
  const [image,setImage] = useState(null);
  const [limit,setLimit] = useState('');
  const [busy,setBusy] = useState(false);
  const [error,setError] = useState('');
  const [reload,setReload] = useState(0);

  useEffect(()=>{
    const controller = new AbortController();
    Promise.all([
      api('/admin/storage','GET',null,true,controller.signal),
      api('/admin/media-settings','GET',null,true,controller.signal),
    ]).then(([data,settings])=>{
      if (controller.signal.aborted) return;
      setOverview(data);setImage(settings);setLimit(String(data.max_upload_mb));setError('');
    }).catch(err=>{if (!controller.signal.aborted) setError(err.message);});
    return ()=>controller.abort();
  },[reload]);

  async function saveImage(event) {
    event.preventDefault();
    if (busy) return;
    setBusy(true);
    try {
      await api('/admin/media-settings','PATCH',{quality:Number(image.quality),max_size:Number(image.max_size)});
      toast.success(tr('Сохранено'));setReload(n=>n+1);
    } catch (err) {toast.error(err.message);}
    finally {setBusy(false);}
  }
  async function saveLimit(value) {
    if (busy || !canManage) return;
    setBusy(true);
    try {
      await api('/admin/storage-policy','PATCH',{max_upload_mb:value});
      toast.success(tr('Сохранено'));setReload(n=>n+1);
    } catch (err) {toast.error(err.message);}
    finally {setBusy(false);}
  }

  return <section className={styles.panel} aria-label={tr('Хранилище и медиа')}>
    <div className={styles.row}><h3>{tr('Хранилище и медиа')}</h3>
      <button type="button" onClick={()=>setReload(n=>n+1)} disabled={busy}>{tr('Обновить')}</button>
    </div>
    {error && <p role="alert" className={styles.empty}>{error}</p>}
    {!overview || !image ? <p role="status" className={styles.hint}>{tr('Загрузка…')}</p> : <>
      <article className={styles.card}>
        <strong>{tr('Файловая система медиа')}</strong>
        <span>{tr('Занято')}: {formatBytes(overview.disk_used_bytes,language)}</span>
        <span>{tr('Свободно')}: {formatBytes(overview.disk_free_bytes,language)}</span>
        <span>{tr('Всего')}: {formatBytes(overview.disk_total_bytes,language)}</span>
        {overview.disk_total_bytes > 0 && overview.disk_used_bytes != null &&
          <progress aria-label={tr('Занято на диске')} value={overview.disk_used_bytes} max={overview.disk_total_bytes}/>}
        <small>{tr('Файловая система может содержать другие данные; нельзя складывать эти показатели с объёмом БД.')}</small>
      </article>
      <article className={styles.card}>
        <strong>{tr('Учтённые данные')}</strong>
        <span>{tr('База данных')}: {formatBytes(overview.database_bytes,language)}</span>
        <span>{tr('Вложения на диске')}: {formatBytes(overview.attachment_bytes,language)} ({overview.attachment_count})</span>
        <span>{tr('Логический объём вложений')}: {formatBytes(overview.logical_attachment_bytes,language)}</span>
        <span>{tr('Сэкономлено дедупликацией')}: {formatBytes(overview.deduplicated_bytes,language)}</span>
        <span>{tr('Аватары')}: {formatBytes(overview.avatar_bytes,language)}</span>
        <small>{tr('Вложения и аватары учитываются в квоте; стикеры и потерянные файлы в этот подсчёт не входят.')}</small>
        <small>{tr('Измерено: {}',fmtDateTime(overview.sampled_at))}</small>
      </article>
      <article className={styles.card}>
        <strong>{tr('Лимиты и хранение')}</strong>
        <span>{tr('Общая квота')}: {overview.storage_limit_mb} MiB</span>
        <span>{tr('Квота пользователя')}: {overview.user_limit_mb ? overview.user_limit_mb+' MiB':tr('Не ограничена')}</span>
        <span>{tr('Резерв свободного места')}: {overview.min_free_mb} MiB</span>
        <span>{tr('Срок хранения вложений, дней')}: {overview.ttl_days}</span>
        <span>{tr('Срок хранения брошенных загрузок, часов')}: {overview.unattached_ttl_hours}</span>
        <small>{tr('Срок хранения распространяется и на старые прикреплённые файлы. Этот экран не удаляет данные.')}</small>
      </article>
      <form className={styles.botForm} onSubmit={event=>{event.preventDefault();saveLimit(Number(limit));}}>
        <strong>{tr('Максимальный размер загрузки')}</strong>
        <label>{tr('Лимит, MiB')}
          <input type="number" className={styles.search} min="1" max={overview.hard_max_upload_mb}
            required value={limit} disabled={!canManage||busy} onChange={event=>setLimit(event.target.value)} />
        </label>
        <small>{tr('Потолок установки: {} MiB',overview.hard_max_upload_mb)}</small>
        <small>{tr('Увеличение потолка требует настроить сервер и прокси. Лимит изменяет только основной администратор.')}</small>
        {canManage && <div className={styles.actions}>
          <button type="submit" disabled={busy}>{tr('Сохранить')}</button>
          <button type="button" disabled={busy} onClick={()=>saveLimit(null)}>{tr('Вернуть настройку установки')}</button>
        </div>}
      </form>
      <form className={styles.botForm} onSubmit={saveImage}>
        <strong>{tr('Сжатие изображений')}</strong>
        <label>{tr('Качество (1–95)')}
          <input type="number" min="1" max="95" required className={styles.search} value={image.quality}
            disabled={busy} onChange={event=>setImage({...image,quality:event.target.value})}/>
        </label>
        <label>{tr('Максимальная сторона, пикселей')}
          <input type="number" min="64" max="4096" required className={styles.search} value={image.max_size}
            disabled={busy} onChange={event=>setImage({...image,max_size:event.target.value})}/>
        </label>
        <small>{tr('Применяется к новым изображениям. Видео пока сохраняется без перекодирования.')}</small>
        <button type="submit" disabled={busy}>{tr('Сохранить')}</button>
      </form>
    </>}
  </section>;
}
