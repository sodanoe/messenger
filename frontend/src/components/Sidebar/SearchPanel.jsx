import { useEffect, useRef, useState } from 'react';
import { tr, useLanguage } from '../../i18n';
import { api } from '../../services/api';
import { ensureContact, searchUsers } from '../../services/contacts';
import { createGroup } from '../../services/groups';
import useAppStore from '../../store/useAppStore';
import MessageSearch from '../MessageSearch';
import { Avatar } from '../PrivateImage';
import { initials } from '../../utils/format';
import { getAvatarColor } from '../../utils/avatarColor';
import { ChevronRight } from './SidebarIcons';
import toast from 'react-hot-toast';
import styles from './Sidebar.module.css';

function ContactBadge({ status }) {
  // An accepted relationship belongs to this user; don't claim it proves
  // reciprocity (the other user may have changed their privacy settings).
  if (status === 'accepted') return <span className={styles.badgeFriends}>{tr('Контакт')}</span>;
  if (status === 'pending') return <span className={styles.badgePending}>{tr('⏳ Ожидает')}</span>;
  return null;
}

function ContactRow({ user, existing, disabled, onClick }) {
  return <button type="button" className={styles.contactRow} onClick={onClick} disabled={disabled}>
    <span className={styles.contactAvatar} style={{ background:getAvatarColor(user.username) }}>
      <Avatar path={user.avatar_url}>{initials(user.username)}</Avatar>
    </span>
    <span className={styles.contactDetails}>
      <span className={styles.contactName}>{user.username}</span>
      <span className={styles.contactDetailsLine}>
        <span className={styles.contactUsername}>@{user.username}</span>
        {existing && <ContactBadge status={user.contactStatus}/>}
        {user.hidden && <span className={styles.badgePending}>{tr("Диалог закрыт")}</span>}
      </span>
    </span>
    {existing ? <span className={user.is_online ? styles.contactStatusOn : styles.contactStatusOff}>
      {tr(user.is_online ? 'в сети' : 'не в сети')}
    </span> : <span className={styles.startChatHint}>{tr('Написать')}</span>}
  </button>;
}

function PeopleResults({ query, onClose, onOpenChat }) {
  const chats = useAppStore(s => s.chats);
  const [contacts,setContacts] = useState([]);
  const [page,setPage] = useState(null);
  const [retry,setRetry] = useState(0);
  const [busy,setBusy] = useState(false);
  const action = useRef(null);
  const term=query.trim();

  useEffect(() => {
    const controller=new AbortController();
    api('/contacts','GET',null,true,controller.signal)
      .then(data => { if (!controller.signal.aborted) setContacts(Array.isArray(data)?data:[]); })
      .catch(() => { if (!controller.signal.aborted) setContacts([]); });
    return () => controller.abort();
  }, []);
  useEffect(() => {
    if (!term) return;
    const controller=new AbortController();
    const timer=setTimeout(async () => {
      try {
        const users=await searchUsers(term,controller.signal);
        if (!controller.signal.aborted) setPage({term,retry,users:Array.isArray(users)?users:[]});
      } catch (error) {
        if (!controller.signal.aborted) setPage({term,retry,users:[],error:error.message || tr('Ошибка поиска')});
      }
    },350);
    return () => { clearTimeout(timer); controller.abort(); };
  },[term,retry]);
  useEffect(() => () => { action.current?.abort(); action.current=null; },[]);

  const direct=chats.filter(chat=>chat.type==='direct');
  const contactById=new Map(contacts.map(item=>[item.contact_user_id,item]));
  const myContacts=direct.map(chat=>({id:chat.other_user_id,chatId:chat.id,username:chat.name||'?',avatar_url:chat.avatar_url,is_online:chat.is_online,hidden:chat.hidden,contactStatus:contactById.get(chat.other_user_id)?.status}))
    .filter(user=>!term || user.username.toLowerCase().includes(term.toLowerCase()));
  const knownIds=new Set(direct.map(chat=>chat.other_user_id));
  const settled=page?.term===term && page?.retry===retry ? page : null;
  const loading=Boolean(term&&!settled);
  const otherUsers=(term&&settled?.users || []).filter(user=>!knownIds.has(user.id));

  function openExisting(user) {
    const state=useAppStore.getState();
    const chat=state.chats.find(item=>item.id===user.chatId);
    if (!chat) return toast.error(tr('Чат не найден'));
    if (chat.hidden) return mutate(async () => ({ id: chat.id }));
    state.setCurrentChat(chat);
    onClose();
  }

  async function mutate(create) {
    if (action.current) return;
    const controller=new AbortController(); action.current=controller; setBusy(true);
    try {
      const result=await create(controller.signal);
      if (!controller.signal.aborted && result?.id) await onOpenChat(result.id,controller.signal);
    } catch (error) {
      if (!controller.signal.aborted) toast.error(error.message);
    } finally {
      if (action.current===controller) { action.current=null; setBusy(false); }
    }
  }

  function start(user) {
    return mutate(async signal => {
      await ensureContact(user.username);
      if (signal.aborted) return null;
      // Do not abort sent mutations. Closing search cancels navigation only.
      return api('/chats/direct','POST',{user_id:user.id});
    });
  }

  function create() {
    const name=prompt(tr('Название группы:'));
    if (!name?.trim()) return;
    mutate(()=>createGroup(name.trim()));
  }

  return <div className={styles.searchPanel}>
    <button type="button" className={styles.createGroupRow} disabled={busy} onClick={create}>
      <span className={styles.createGroupIcon} aria-hidden="true">👥</span>
      <span className={styles.createGroupLabel}>{tr('Создать закрытую группу')}</span>
      <span className={styles.createGroupChevron}><ChevronRight/></span>
    </button>
    <div className={styles.sectionLabel}>{tr('Контакты')}</div>
    <div className={styles.contactsList}>
      {!myContacts.length && !term && <div className={styles.searchEmpty}>{tr('Нет контактов')}</div>}
      {!myContacts.length && term && !otherUsers.length && !loading && !settled?.error &&
        <div className={styles.searchEmpty}>{tr('Ничего не найдено')}</div>}
      {myContacts.map(user=><ContactRow key={user.chatId} user={user} existing disabled={busy} onClick={()=>openExisting(user)}/>)}
    </div>
    {otherUsers.length>0 && <>
      <div className={styles.sectionLabel}>{tr('Другие пользователи')}</div>
      <div className={styles.contactsList}>
        {otherUsers.map(user=><ContactRow key={user.id} user={user} disabled={busy} onClick={()=>start(user)}/>)}
      </div>
    </>}
    {loading && <div role="status" className={styles.searchEmpty}>{tr('Поиск...')}</div>}
    {term && settled?.error && <div role="alert" className={styles.searchEmpty}>{settled.error} <button type="button" onClick={()=>setRetry(value=>value+1)}>{tr('Повторить')}</button></div>}
  </div>;
}

export default function SearchPanel({ onClose, onOpenChat }) {
  useLanguage();
  const [query,setQuery]=useState('');
  const [mode,setMode]=useState('people');
  function selectMode(next) {
    setMode(next);
    setQuery(value=>Array.from(value).slice(0,next==='people'?64:128).join(''));
  }
  return <aside className={`${styles.sidebar} sidebar`}>
    <div className={styles.header}>
      <input className={styles.searchHeaderInput}
        aria-label={tr(mode==='people'?'Поиск контактов и пользователей...':'Поиск по сообщениям...')}
        placeholder={tr(mode==='people'?'Поиск контактов и пользователей...':'Поиск по сообщениям...')}
        maxLength={mode==='people'?64:128} value={query} onChange={event=>setQuery(event.target.value)} autoFocus/>
      <button type="button" className={styles.closeBtnMobile} onClick={onClose} title={tr('Закрыть')}>✕</button>
    </div>
    <div className={styles.searchTabs} role="group" aria-label={tr('Поиск')}>
      <button type="button" aria-pressed={mode==='people'} onClick={()=>selectMode('people')}>{tr('Контакты')}</button>
      <button type="button" aria-pressed={mode==='messages'} onClick={()=>selectMode('messages')}>{tr('Сообщения')}</button>
    </div>
    {mode==='people' ? <PeopleResults query={query} onClose={onClose} onOpenChat={onOpenChat}/> :
      <MessageSearch query={query} onOpen={(item,signal)=>onOpenChat(item.chat_id,signal,item)}/>}
  </aside>;
}
