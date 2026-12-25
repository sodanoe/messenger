import {useState} from 'react';
import {tr} from '../../i18n';
import {api} from '../../services/api';
import {usePagedApiList} from '../../hooks/usePagedApiList';
import {fmtDateTime} from '../../utils/format';
import IntegrationSecret from './IntegrationSecret';
import toast from 'react-hot-toast';
import styles from './AdminInvitesPanel.module.css';

const statusLabels={active:'Активен',expired:'Истекло',revoked:'Отозвано',blocked:'Адрес запрещён'};
const deliveryLabels={
  delivered:'Доставлено',retrying:'Повторная попытка',cancelled:'Отменено',
  blocked_target:'Адрес запрещён',payload_error:'Ошибка подготовки',rate_limited:'Лимит отправки',
  http_error:'Ошибка HTTP',network_error:'Ошибка соединения',failed:'Ошибка доставки',
};

function OutgoingForm({bot,hosts,onIssued}) {
  const [name,setName]=useState('');
  const [query,setQuery]=useState('');
  const [chatId,setChatId]=useState('');
  const [target,setTarget]=useState('');
  const [trigger,setTrigger]=useState('');
  const [ttl,setTtl]=useState(30);
  const [busy,setBusy]=useState(false);
  const choices=usePagedApiList(`/admin/bots/${bot.id}/webhook-chats?limit=30&q=${encodeURIComponent(query.trim())}`,'chats');
  const available=choices.page?.chats??[];
  const validChat=available.some(chat=>String(chat.id)===chatId);
  async function issue(event) {
    event.preventDefault();
    if (busy||!validChat||!name.trim()||!target.trim()||!trigger) return;
    if (!confirm(tr('Разрешить отправку совпавших сообщений внешнему сервису?'))) return;
    setBusy(true);
    try {
      const result=await api(`/admin/bots/${bot.id}/outgoing-webhooks`,'POST',{
        name:name.trim(),chat_id:Number(chatId),target_url:target.trim(),trigger,ttl_days:ttl,
      });
      setName('');onIssued(result.token);
    } catch(e){toast.error(e.message);choices.reload();}
    finally{setBusy(false);}
  }
  return <form className={styles.botForm} onSubmit={issue}>
    <h3>{tr('Новый исходящий вебхук')}</h3>
    <p className={styles.hint}>{tr('Разрешённые домены: {}',hosts.join(', '))}</p>
    <label>{tr('Название вебхука')}<input className={styles.search} value={name} onChange={e=>setName(e.target.value)} maxLength={64} required/></label>
    <input className={styles.search} aria-label={tr('Поиск чата вебхука')} placeholder={tr('Поиск чата вебхука')} value={query} onChange={e=>{setQuery(e.target.value);setChatId('');}} maxLength={128}/>
    <label>{tr('Чат вебхука')}<select aria-label={tr('Чат вебхука')} value={validChat?chatId:''} onChange={e=>setChatId(e.target.value)} required>
      <option value="">{tr('Выберите чат')}</option>
      {available.map(chat=><option key={chat.id} value={chat.id}>{chat.name||'#'+chat.id}</option>)}
    </select></label>
    {choices.error ? <div role="alert" className={styles.empty}>{choices.error}<button type="button" onClick={choices.reload}>{tr('Повторить')}</button></div>
      : !choices.page ? <small>{tr('Загрузка...')}</small>
      : !available.length ? <small>{tr('Нет доступных групп или каналов')}</small>
      : choices.page.next_cursor!=null&&<button type="button" disabled={choices.more} onClick={choices.loadMore}>{tr('Показать ещё')}</button>}
    <label>{tr('HTTPS-адрес получателя')}<input className={styles.search} type="url" aria-label={tr('HTTPS-адрес получателя')} value={target} onChange={e=>setTarget(e.target.value)} placeholder="https://example.org/hook" maxLength={1024} required/></label>
    <label>{tr('Первое слово сообщения')}<input className={styles.search} aria-label={tr('Первое слово сообщения')} value={trigger} onChange={e=>setTrigger(e.target.value)} placeholder="!backup" maxLength={64} pattern={String.raw`\S+`} required/></label>
    <label>{tr('Срок действия')}<select value={ttl} onChange={e=>setTtl(Number(e.target.value))}>
      {[7,30,90,365].map(days=><option key={days} value={days}>{tr('{} дней',days)}</option>)}
    </select></label>
    <button type="submit" disabled={busy||!validChat||!name.trim()||!target.trim()||!trigger}>{tr('Создать вебхук')}</button>
  </form>;
}

export default function OutgoingWebhooksPanel({bot}) {
  const path=`/admin/bots/${bot.id}/outgoing-webhooks`;
  const {page,error,more,reload,loadMore}=usePagedApiList(path+'?limit=30','webhooks');
  const [secret,setSecret]=useState('');
  const [busy,setBusy]=useState(false);
  const hosts=page?.allowed_hosts??[];
  async function revoke(hook) {
    if (busy||!confirm(tr('Отозвать исходящий вебхук? Новые события отправляться не будут.'))) return;
    setBusy(true);setSecret('');
    try{await api(path+'/'+hook.id,'DELETE');reload();toast.success(tr('Вебхук отозван'));}
    catch(e){toast.error(e.message);}
    finally{setBusy(false);}
  }
  return <>
    <p className={styles.hint}>{tr('Исходящий вебхук отправляет текст человеческих сообщений внешнему сервису, только если первое слово совпало с заданной командой. Сообщения ботов не пересылаются.')}</p>
    {page&&!hosts.length&&<div role="status" className={styles.card}>
      <strong>{tr('Исходящие вебхуки выключены')}</strong>
      <small>{tr('Владелец сервера может разрешить конкретные публичные HTTPS-домены в настройках установки. Пока список пуст, сетевые запросы не выполняются.')}</small>
    </div>}
    {bot.is_active&&hosts.length>0&&<OutgoingForm bot={bot} hosts={hosts} onIssued={key=>{setSecret(key);reload();}}/>}
    <IntegrationSecret secret={secret} onClear={()=>setSecret('')} title="Сохраните ключ подписи сейчас"
      hint="Ключ нужен получателю для проверки HMAC. Он показывается один раз; не отправляйте его в чат и не сохраняйте в Git."/>
    <div className={styles.row}><h3>{tr('Исходящие вебхуки')}</h3><button type="button" onClick={()=>{setSecret('');reload();}}>{tr('Обновить список')}</button></div>
    {error?<div role="alert" className={styles.empty}>{error}<button onClick={reload}>{tr('Повторить')}</button></div>
      :!page?<div className={styles.empty}>{tr('Загрузка...')}</div>:<div className={styles.list}>
        {!page.webhooks.length&&<p className={styles.empty}>{tr('Нет вебхуков')}</p>}
        {page.webhooks.map(hook=><article key={hook.id} data-outgoing-webhook-id={hook.id} className={styles.card}>
          <div className={styles.row}><strong>{hook.name}</strong><span className={styles.status} data-status={hook.status}>{tr(statusLabels[hook.status])}</span></div>
          <small>{hook.chat_name||'#'+hook.chat_id} · <code>{hook.trigger}</code></small>
          <code className={styles.secret}>{hook.target_url}</code>
          <small>{tr('Действует до: {}',fmtDateTime(hook.expires_at))}</small>
          {hook.last_attempt_at&&<small>{tr('Последняя попытка: {}',fmtDateTime(hook.last_attempt_at))} · {tr(deliveryLabels[hook.last_result]||'Ошибка доставки')}{hook.last_http_status!=null&&` (HTTP ${hook.last_http_status})`}</small>}
          {hook.dropped_count>0&&<small role="alert">{tr('Пропущено из-за переполнения очереди: {}',hook.dropped_count)}</small>}
          {['active','blocked'].includes(hook.status)&&<button type="button" disabled={busy} className={styles.danger} onClick={()=>revoke(hook)}>{tr('Отозвать')}</button>}
        </article>)}
        {page.next_cursor!=null&&<button type="button" disabled={more} onClick={loadMore}>{tr(more?'Загрузка...':'Показать ещё')}</button>}
      </div>}
  </>;
}
