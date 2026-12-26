import {useState} from 'react';
import {tr} from '../../i18n';
import {api} from '../../services/api';
import {API_BASE} from '../../config';
import {usePagedApiList} from '../../hooks/usePagedApiList';
import {fmtDateTime} from '../../utils/format';
import IntegrationSecret from './IntegrationSecret';
import WebhookChatPicker from './WebhookChatPicker';
import { useWebhookChatPicker } from '../../hooks/useWebhookChatPicker';
import { IntegrationExpiry, IntegrationStatus } from './IntegrationFields';
import toast from 'react-hot-toast';
import styles from './AdminInvitesPanel.module.css';


export default function IncomingWebhooksPanel({bot}) {
  const [name,setName] = useState('');
  const [ttl,setTtl] = useState(30);
  const [secret,setSecret] = useState('');
  const [busy,setBusy] = useState(false);
  const path = `/admin/bots/${bot.id}/webhooks`;
  const {page,error,more,reload,loadMore} = usePagedApiList(path+'?limit=30','webhooks');
  const picker = useWebhookChatPicker(bot.id);
  const {validChat, chatId} = picker;
  const endpoint = API_BASE() + '/hooks/incoming';

  async function issue(event) {
    event.preventDefault();
    if (busy || !bot.is_active || !validChat || !name.trim()) return;
    setBusy(true);setSecret('');
    try {
      const result = await api(path,'POST',{name:name.trim(),chat_id:Number(chatId),ttl_days:ttl});
      setSecret(result.token);setName('');reload();
    } catch (e) {toast.error(e.message);picker.reload();}
    finally {setBusy(false);}
  }
  async function revoke(hook) {
    if (busy || !confirm(tr('Отозвать вебхук? Он больше не сможет отправлять сообщения.'))) return;
    setBusy(true);setSecret('');
    try {await api(path+'/'+hook.id,'DELETE');reload();toast.success(tr('Вебхук отозван'));}
    catch (e) {toast.error(e.message);}
    finally {setBusy(false);}
  }
  async function copyUrl() {
    try {await navigator.clipboard.writeText(endpoint);toast.success(tr('Скопировано'));}
    catch {window.prompt(tr('Скопируй код:'),endpoint);}
  }

  return <>
    <p className={styles.hint}>{tr('Входящий вебхук отправляет сообщения только в выбранный канал или группу. Добавьте бота в чат перед созданием вебхука.')}</p>
    <div className={styles.card}>
      <strong>POST</strong><code className={styles.secret}>{endpoint}</code>
      <small>{tr('Передавайте ключ в заголовке Authorization: Bearer, не в адресе. Тело JSON: text; event_id необязателен и предотвращает дубли при повторе.')}</small>
      <button type="button" onClick={copyUrl}>{tr('Скопировать адрес')}</button>
    </div>
    {bot.is_active && <form className={styles.botForm} onSubmit={issue}>
      <h3>{tr('Новый входящий вебхук')}</h3>
      <label>{tr('Название вебхука')}<input className={styles.search} value={name} onChange={e=>setName(e.target.value)} maxLength={64} required/></label>
      <WebhookChatPicker picker={picker}/>
      <IntegrationExpiry value={ttl} onChange={setTtl}/>
      <button type="submit" disabled={busy||!name.trim()||!validChat}>{tr('Создать вебхук')}</button>
    </form>}
    <IntegrationSecret secret={secret} onClear={()=>setSecret('')}/>
    <div className={styles.row}><h3>{tr('Входящие вебхуки')}</h3><button type="button" onClick={()=>{setSecret('');reload();picker.reload();}}>{tr('Обновить список')}</button></div>
    {error ? <div role="alert" className={styles.empty}>{error}<button onClick={reload}>{tr('Повторить')}</button></div>
      : !page? <div className={styles.empty}>{tr('Загрузка...')}</div> : <div className={styles.list}>
        {!page.webhooks.length && <p className={styles.empty}>{tr('Нет вебхуков')}</p>}
        {page.webhooks.map(hook=><article key={hook.id} data-webhook-id={hook.id} className={styles.card}>
          <div className={styles.row}><strong>{hook.name}</strong><IntegrationStatus status={hook.status}/></div>
          <code>{hook.prefix}…</code>
          <small>{hook.chat_name || '#'+hook.chat_id}</small>
          <small>{tr('Действует до: {}',fmtDateTime(hook.expires_at))}</small>
          {hook.status==='active' && <button type="button" disabled={busy} className={styles.danger} onClick={()=>revoke(hook)}>{tr('Отозвать')}</button>}
        </article>)}
        {page.next_cursor!=null && <button type="button" disabled={more} onClick={loadMore}>{tr(more?'Загрузка...':'Показать ещё')}</button>}
      </div>}
  </>;
}
