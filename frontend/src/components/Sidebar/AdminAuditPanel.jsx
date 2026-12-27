import { tr, useLanguage } from '../../i18n';
import { usePagedApiList } from '../../hooks/usePagedApiList';
import styles from './AdminInvitesPanel.module.css';

const labels = {
  'user.promote': 'Назначен администратор',
  'user.demote': 'Сняты права администратора',
  'user.activate': 'Аккаунт активирован',
  'user.deactivate': 'Аккаунт отключён',
  'user.revoke_sessions': 'Сеансы пользователя завершены',
  'user.mfa_owner_recover': 'Локальное восстановление 2FA владельца',
  'user.issue_reset': 'Выдан код сброса пароля',
  'invite.create': 'Приглашение создано',
  'invite.revoke': 'Приглашение отозвано',
  'invite.delete': 'Приглашение удалено',
  'invite.cleanup': 'Очистка приглашений',
  'bot.create': 'Бот создан',
  'bot.activate': 'Бот активирован',
  'bot.deactivate': 'Бот отключён',
  'token.issue': 'Токен бота выпущен',
  'token.revoke': 'Токен бота отозван',
  'incoming.issue': 'Входящий вебхук создан',
  'incoming.revoke': 'Входящий вебхук отозван',
  'outgoing.issue': 'Исходящий вебхук создан',
  'outgoing.revoke': 'Исходящий вебхук отозван',
  'storage.limit': 'Изменён лимит загрузки',
  'storage.reset': 'Сброшен лимит загрузки',
  'media.update': 'Изменены настройки сжатия',
  'media.quarantine.request': 'Запрошен карантин файлов',
  'media.quarantine.result': 'Карантин файлов завершил обработку',
  'media.restore.request': 'Запрошено восстановление файлов',
  'media.restore.result': 'Восстановление файлов завершило обработку',
  'media.purge.request': 'Запрошено удаление из карантина',
  'media.purge.result': 'Удаление из карантина завершило обработку',
};

function details(entry) {
  return [
    tr('Администратор #{}', entry.actor_id),
    entry.target_id ? tr('Объект #{}', entry.target_id) : tr('Весь сервер'),
    entry.bot_id && tr('Бот #{}', entry.bot_id),
    entry.ttl_hours && tr('Срок: {} ч', entry.ttl_hours),
    entry.deleted_count && tr('Удалено приглашений: {}', entry.deleted_count),
    entry.max_upload_mb && tr('Лимит: {} МБ', entry.max_upload_mb),
  ].filter(Boolean).join(' · ');
}

export default function AdminAuditPanel() {
  useLanguage();
  const {page, error, more, reload, loadMore} = usePagedApiList('/admin/audit?limit=30', 'entries');
  return <section className={styles.panel} aria-label={tr('Журнал действий')}>
    <h3>{tr('Журнал действий')}</h3>
    <div className={styles.toolbar}>
      <button type="button" onClick={reload}>{tr('Обновить')}</button>
      <span className={styles.hint}>{tr('Сначала новые записи. Время указано в UTC.')}</span>
    </div>
    {error ? <p role="alert" className={styles.empty}>{error}</p> : !page && <p role="status">{tr('Загрузка…')}</p>}
    {page?.entries.length === 0 && <p className={styles.empty}>{tr('Записей пока нет')}</p>}
    {page?.entries.map(entry => <article className={styles.card} key={entry.id}>
      <div className={styles.row}>
        <strong>{tr(labels[entry.action] ?? entry.action)}</strong>
        <small><time dateTime={entry.created_at}>{new Date(entry.created_at).toISOString().slice(0,19).replace('T', ' ')} UTC</time></small>
      </div>
      <small>{details(entry)}</small>
    </article>)}
    {page?.next_cursor != null && <button type="button" disabled={more} onClick={loadMore}>
      {tr(more ? 'Загрузка…' : 'Показать ещё')}
    </button>}
  </section>;
}
