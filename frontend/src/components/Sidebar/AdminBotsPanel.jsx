import {useState} from 'react';
import {tr,useLanguage} from '../../i18n';
import {api} from '../../services/api';
import {usePagedApiList} from '../../hooks/usePagedApiList';
import {fmtDateTime} from '../../utils/format';
import IntegrationSecret from './IntegrationSecret';
import IncomingWebhooksPanel from './IncomingWebhooksPanel';
import OutgoingWebhooksPanel from './OutgoingWebhooksPanel';
import toast from 'react-hot-toast';
import styles from './AdminInvitesPanel.module.css';

const scopeLabels = {
  'chats:read':'Список чатов',
  'messages:read':'Чтение сообщений',
  'messages:write':'Отправка сообщений',
};
const statusLabels = {active:'Активен',expired:'Истекло',revoked:'Отозвано'};

function BotTokens({bot,onBack,onChanged}) {
  const language = useLanguage();
  const [mode,setMode] = useState('tokens');
  const [name,setName] = useState('');
  const [scopes,setScopes] = useState(['messages:write']);
  const [ttl,setTtl] = useState(30);
  const [secret,setSecret] = useState('');
  const [busy,setBusy] = useState(false);
  const path = `/admin/bots/${bot.id}/tokens`;
  const {page,error,more,reload,loadMore} = usePagedApiList(path+'?limit=30','tokens');
  async function issue(event) {
    event.preventDefault();
    if (busy || !bot.is_active || !scopes.length || !name.trim()) return;
    setBusy(true);setSecret('');
    try {
      const result = await api(path,'POST',{name:name.trim(),scopes,ttl_days:ttl});
      setSecret(result.token);setName('');reload();
    } catch (e) {toast.error(e.message);}
    finally {setBusy(false);}
  }
  async function revoke(token) {
    if (busy || !confirm(tr('Отозвать API-токен? Интеграция потеряет доступ.'))) return;
    setBusy(true);setSecret('');
    try {await api(path+'/'+token.id,'DELETE');reload();toast.success(tr('Токен отозван'));}
    catch (e) {toast.error(e.message);}
    finally {setBusy(false);}
  }
  async function toggleActive() {
    if (busy || !confirm(tr(bot.is_active ? 'Деактивировать бота {}? Все токены и вебхуки будут отозваны.' : 'Активировать бота {}? Потребуются новые токены.',bot.username))) return;
    setBusy(true);setSecret('');
    try {
      const result = await api(`/admin/bots/${bot.id}/active`,'PATCH',{active:!bot.is_active});
      onChanged(result);reload();
    } catch(e) {toast.error(e.message);}
    finally {setBusy(false);}
  }
  return <section className={styles.panel} aria-label={tr(mode==='tokens'?'API-токены бота':mode==='hooks'?'Входящие вебхуки':'Исходящие вебхуки')} lang={language}>
    <button type="button" onClick={onBack}>{tr('К списку ботов')}</button>
    <div className={styles.row}><h3>{bot.username}</h3><span className={styles.status} data-status={bot.is_active?'active':'inactive'}>{tr(bot.is_active?'Активен':'Деактивирован')}</span></div>
    <p className={styles.hint}>{tr('Бот видит только чаты, в которых состоит, и не может войти как сотрудник.')}</p>
    <button type="button" className={bot.is_active?styles.danger:''} disabled={busy} onClick={toggleActive}>{tr(bot.is_active?'Деактивировать':'Активировать')}</button>
    <div className={styles.integrationTabs} role="group" aria-label={tr('Интеграции бота')}>
      <button type="button" aria-pressed={mode==='tokens'} onClick={()=>{setMode('tokens');setSecret('');}}>{tr('API-токены')}</button>
      <button type="button" aria-pressed={mode==='hooks'} onClick={()=>{setMode('hooks');setSecret('');}}>{tr('Входящие')}</button>
      <button type="button" aria-pressed={mode==='outgoing'} onClick={()=>{setMode('outgoing');setSecret('');}}>{tr('Исходящие')}</button>
    </div>
    {mode==='hooks' ? <IncomingWebhooksPanel key={String(bot.is_active)} bot={bot}/> : mode==='outgoing' ? <OutgoingWebhooksPanel key={String(bot.is_active)} bot={bot}/> : <>
    {bot.is_active && <form className={styles.botForm} onSubmit={issue}>
      <h3>{tr('Новый API-токен')}</h3>
      <label>{tr('Название токена')}<input className={styles.search} value={name} onChange={e=>setName(e.target.value)} maxLength={64} required/></label>
      <fieldset className={styles.scopeList}><legend>{tr('Права токена')}</legend>
        {Object.entries(scopeLabels).map(([scope,label])=><label key={scope}>
          <input type="checkbox" checked={scopes.includes(scope)} onChange={e=>setScopes(old=>e.target.checked?[...old,scope]:old.filter(s=>s!==scope))}/>{tr(label)}
        </label>)}
      </fieldset>
      <label>{tr('Срок действия')}<select value={ttl} onChange={e=>setTtl(Number(e.target.value))}>
        {[7,30,90,365].map(days=><option key={days} value={days}>{tr('{} дней',days)}</option>)}
      </select></label>
      <button type="submit" disabled={busy||!name.trim()||!scopes.length}>{tr('Создать токен')}</button>
    </form>}
    <IntegrationSecret secret={secret} onClear={()=>setSecret('')}/>
    <div className={styles.row}><h3>{tr('API-токены')}</h3><button type="button" onClick={()=>{setSecret('');reload();}}>{tr('Обновить список')}</button></div>
    {error ? <div role="alert" className={styles.empty}>{error}<button onClick={reload}>{tr('Повторить')}</button></div>
      : !page? <div className={styles.empty}>{tr('Загрузка...')}</div> : <div className={styles.list}>
        {!page.tokens.length && <p className={styles.empty}>{tr('Нет токенов')}</p>}
        {page.tokens.map(token=><article key={token.id} data-bot-token-id={token.id} className={styles.card}>
          <div className={styles.row}><strong>{token.name}</strong><span className={styles.status} data-status={token.status}>{tr(statusLabels[token.status])}</span></div>
          <code>{token.prefix}…</code>
          <small>{token.scopes.map(scope=>tr(scopeLabels[scope])).join(' · ')}</small>
          <small>{tr('Действует до: {}',fmtDateTime(token.expires_at))}</small>
          {token.status==='active' && <button type="button" disabled={busy} className={styles.danger} onClick={()=>revoke(token)}>{tr('Отозвать')}</button>}
        </article>)}
        {page.next_cursor!=null && <button type="button" disabled={more} onClick={loadMore}>{tr(more?'Загрузка...':'Показать ещё')}</button>}
      </div>}
    </>}
  </section>;
}

export default function AdminBotsPanel() {
  useLanguage();
  const [bot,setBot] = useState(null);
  const [name,setName] = useState('');
  const [query,setQuery] = useState('');
  const [busy,setBusy] = useState(false);
  const {page,error,more,reload,loadMore} = usePagedApiList('/admin/bots?limit=30&q='+encodeURIComponent(query.trim()),'bots');
  async function create(event) {
    event.preventDefault();
    if (busy || name.trim().length<3) return;
    setBusy(true);
    try {const result=await api('/admin/bots','POST',{username:name.trim()});setName('');reload();setBot(result);}
    catch(e){toast.error(e.message);}
    finally{setBusy(false);}
  }
  if (bot) return <BotTokens key={bot.id} bot={bot} onBack={()=>{setBot(null);reload();}} onChanged={setBot}/>;
  return <section className={styles.panel} aria-label={tr('Управление ботами')}>
    <h3>{tr('Боты')}</h3>
    <p className={styles.hint}>{tr('Создайте отдельного бота, добавьте его в нужные чаты и выдайте токен только с необходимыми правами.')}</p>
    <form className={styles.botForm} onSubmit={create}>
      <label>{tr('Имя бота')}<input className={styles.search} value={name} onChange={e=>setName(e.target.value)} maxLength={64} minLength={3} required/></label>
      <button type="submit" disabled={busy||name.trim().length<3}>{tr('Создать бота')}</button>
    </form>
    <input className={styles.search} aria-label={tr('Поиск ботов')} placeholder={tr('Поиск ботов')} value={query} onChange={e=>setQuery(e.target.value)} maxLength={64}/>
    {error ? <div role="alert" className={styles.empty}>{error}<button onClick={reload}>{tr('Повторить')}</button></div>
      : !page? <div className={styles.empty}>{tr('Загрузка...')}</div> : <div className={styles.list}>
      {!page.bots.length && <p className={styles.empty}>{tr('Боты не найдены')}</p>}
      {page.bots.map(item=><article key={item.id} className={styles.card} data-bot-id={item.id}>
        <div className={styles.row}><strong>{item.username}</strong><span className={styles.status} data-status={item.is_active?'active':'inactive'}>{tr(item.is_active?'Активен':'Деактивирован')}</span></div>
        <button type="button" onClick={()=>setBot(item)}>{tr('API-токены')}</button>
      </article>)}
      {page.next_cursor!=null && <button type="button" disabled={more} onClick={loadMore}>{tr(more?'Загрузка...':'Показать ещё')}</button>}
    </div>}
  </section>;
}
