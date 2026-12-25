import { tr } from '../../i18n';
import styles from './AdminInvitesPanel.module.css';

export default function WebhookChatPicker({picker}) {
  const {query, changeQuery, chatId, setChatId, available, validChat, error, page, more, reload, loadMore} = picker;
  return <>
    <input className={styles.search} aria-label={tr('Поиск чата вебхука')} placeholder={tr('Поиск чата вебхука')}
      value={query} onChange={e => changeQuery(e.target.value)} maxLength={128}/>
    <label>{tr('Чат вебхука')}
      <select aria-label={tr('Чат вебхука')} value={validChat ? chatId : ''} onChange={e => setChatId(e.target.value)} required>
        <option value="">{tr('Выберите чат')}</option>
        {available.map(chat => <option key={chat.id} value={chat.id}>{chat.name || '#' + chat.id}</option>)}
      </select>
    </label>
    {error ? <div role="alert" className={styles.empty}>{error}<button type="button" onClick={reload}>{tr('Повторить')}</button></div>
      : !page ? <small>{tr('Загрузка...')}</small>
      : !available.length ? <small>{tr('Нет доступных групп или каналов')}</small>
      : page.next_cursor != null && <button type="button" disabled={more} onClick={loadMore}>{tr('Показать ещё')}</button>}
  </>;
}
