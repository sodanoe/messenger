import { useEffect, useState,useRef } from 'react';
import { tr } from '../../../i18n';
import toast from 'react-hot-toast';
import ActionMenu from '../../ActionMenu/ActionMenu';
import { isTouchLayout } from '../../../utils/viewport';
import { closeDirectConversation, markUnreadAndClose, setChatFavorite } from '../../../services/chats';
import { setChatNotifications } from '../../../services/notificationPreferences';
import useAppStore from '../../../store/useAppStore';
import { partitionCategories } from '../../../utils/chatCategories';
import {useChatCategories} from '../../../hooks/useChatCategories';
import {CategoryManager,MoveCategoryDialog} from './CategoryDialog';
import { readCollapsedSections, toggleCollapsedSection, writeCollapsedSections, sectionUnreadCount } from '../../../utils/sidebarPreferences';
import { badgeText } from '../../../utils/sidebarBadges';
import { chatMuted } from '../../../utils/notificationPreferences';
import ChatListItem from './ChatListItem/ChatListItem';
import styles from './ChatList.module.css';

export default function ChatList({ chats, filter = "all", mentions, onCatalog,managing,onManage,onCloseManager }) {
  const [menu,setMenu] = useState(null);
  const [pending,setPending] = useState(null);
  const currentChat = useAppStore(s => s.currentChat);
  const me = useAppStore(s => s.me);
  const session=useAppStore(s=>s.sessionVersion);
  const categoryState=useChatCategories(me?.id,session);
  const [moveChatId,setMoveChatId]=useState(null);
  const drag=useRef(null);
  const [dropTarget,setDropTarget]=useState(null);
  const { setCurrentChat } = useAppStore.getState();
  const [collapsed,setCollapsed]=useState(()=>readCollapsedSections(me?.id));
  function toggleSection(key) {
    const next=toggleCollapsedSection(collapsed,key);
    setCollapsed(next);writeCollapsedSections(me?.id,next);
  }


  const {favorites,active,archived,categories,assignments}=partitionCategories(chats,filter,categoryState.snapshot);
  const visibleChats=[...favorites,...active,...categories.flatMap(cat=>cat.chats),...archived];
  const moveChat=visibleChats.find(chat=>chat.id===moveChatId);

  const menuChat = menu?.opener?.isConnected && visibleChats.find(chat=>chat.id === menu.id);
  useEffect(()=>{
    if (!menu) return;
    const dismiss = ()=>setMenu(null);
    window.addEventListener('resize',dismiss);
    return ()=>window.removeEventListener('resize',dismiss);
  },[menu]);

  function openActions(event, chat) {
    const opener = event.currentTarget;
    opener.focus({preventScroll:true});
    if (menu?.id === chat.id && menuChat) {setMenu(null);return;}
    const rect = opener.getBoundingClientRect();
    const viewport = window.visualViewport;
    const bottom = (viewport?.offsetTop || 0) + (viewport?.height || window.innerHeight);
    setMenu({id:chat.id, opener, compact:isTouchLayout(), fromLongPress: Boolean(event.fromLongPress),
      position:{left:Math.max(8,Math.min(rect.right-220,window.innerWidth-228)),
        top:Math.max(8,Math.min(rect.bottom,bottom-184))}});
  }

  async function runAction(chat, action) {
    if (pending) return;
    setPending(chat.id);
    try {
      if (action === 'hide') {
        if (await closeDirectConversation(chat.id)) toast.success(tr("Диалог закрыт только у вас. История сохранена."));
      } else if (action === 'favorite') {
        await setChatFavorite(chat.id,!chat.favorite);
      } else if (action === 'mute') {
        const data = await setChatNotifications(chat.id,!chatMuted(me,chat));
        if (data) toast.success(tr(data.notifications_muted ? "Уведомления отключены" : "Уведомления включены"));
      } else if (action === 'unread') {
        if (await markUnreadAndClose(chat.id)) toast.success(tr("Чат отмечен непрочитанным"));
      }
    } catch (error) {toast.error(error.message);}
    finally {setPending(null);}
  }

  function actionsFor(chat) {
    const muted = chatMuted(me,chat);
    const entries = [
      {key:'favorite',label:tr(chat.favorite ? 'Убрать из избранного' : 'Добавить в избранное'),icon:chat.favorite?'★':'☆'},
      {key:'mute',label:tr(muted ? 'Включить уведомления чата' : 'Отключить уведомления чата'),icon:muted?'🔔':'🔕'},
    ];
    if (chat.last_message_id) entries.push({key:'unread',label:tr('Отметить непрочитанным'),icon:'✉'});
    if (chat.type === 'direct') entries.push({key:'hide',label:tr('Закрыть диалог'),icon:'×'});
    const actions=entries.map(item=>({...item, disabled:pending != null, run:()=>runAction(chat,item.key)}));
    if(categories.length&&chat.id>0)actions.push({key:'category',label:tr('Переместить в категорию'),icon:'▤',disabled:categoryState.busy,run:()=>setMoveChatId(chat.id)});
    return actions;
  }

  async function assignCategory(chat,categoryId){
    const success=await categoryState.mutate({type:'assign',chatId:chat.id,categoryId});
    if(success&&(chat.favorite||chat.archived))toast.success(tr('Избранное и архив остаются в своих разделах.'));
    return success;
  }

  function renderChat(chat) {
    return (
      <ChatListItem
          key={`${chat.type}-${chat.id}`}
          id={chat.id}
          type={chat.type}
          channel={chat.channel}
          archived={chat.archived}
          name={chat.name || (chat.type === 'group' ? tr("Безымянная группа") : tr("Пользователь"))}
          isOnline={chat.is_online}
          hasUnread={chat.has_unread}
          muted={chatMuted(me,chat)}
          mentionBadge={mentions?.byChat?.[chat.id] ? badgeText(mentions.byChat[chat.id],mentions.partial) : ''}
          inactive={chat.peer_active === false}
          isActive={current_chat_is_active(currentChat, chat)}
          avatarUrl={chat.avatar_url}
          onDragCategory={categories.length&&chat.id>0&&!isTouchLayout()&&!categoryState.busy?event=>{
            drag.current=chat.id;event.dataTransfer.setData('application/x-messenger-chat',String(chat.id));event.dataTransfer.effectAllowed='move';setMenu(null);
          }:undefined}
          onDragCategoryEnd={()=>{drag.current=null;setDropTarget(null);}}
          onClick={() => setCurrentChat(chat)}
          onActions={event=>openActions(event,chat)}
          actionsOpen={Boolean(menuChat && menuChat.id===chat.id)}
        />
    );
  }

  const sections = [
    { key:'favorites',label:tr('Избранное'),chats:favorites },
    { key:'channels',label:tr('Каналы'),chats:active.filter(chat=>chat.channel),catalog:true },
    { key:'groups',label:tr('Группы'),chats:active.filter(chat=>chat.type==='group'&&!chat.channel) },
    { key:'direct',label:tr('Личные диалоги'),chats:active.filter(chat=>chat.type==='direct') },
    ...categories.map(cat=>({key:'cat:'+cat.id,id:cat.id,label:cat.name,chats:cat.chats,custom:true})),
    { key:'archive',label:tr('Архив'),chats:archived },
  ];
  const empty=!visibleChats.length;
  return <div className={styles.list} onScroll={()=>setMenu(null)} data-sidebar-list="">
    {sections.filter(section=>section.chats.length || (section.custom&&filter==='all') || (section.catalog && ['all','channel'].includes(filter))).map(section=>{
      const closed=Boolean(collapsed[section.key]);
      const unread=closed?sectionUnreadCount(section.chats):0;
      const visible=closed?section.chats.filter(chat=>current_chat_is_active(currentChat,chat)):section.chats;
      return <section key={section.key} className={styles.section} data-category-drop={section.custom&&dropTarget===section.id||undefined} aria-label={section.label} data-sidebar-section={section.key}
        onDragOver={section.custom?event=>{if(drag.current!=null&&!categoryState.busy){event.preventDefault();event.dataTransfer.dropEffect='move';setDropTarget(section.id);}}:undefined}
        onDragLeave={section.custom?event=>{if(!(event.relatedTarget instanceof Node)||!event.currentTarget.contains(event.relatedTarget))setDropTarget(null);}:undefined}
        onDrop={section.custom?event=>{if(drag.current==null)return;event.preventDefault();event.stopPropagation();const chatId=drag.current;drag.current=null;setDropTarget(null);const chat=visibleChats.find(item=>item.id===chatId);if(!categoryState.busy&&chat&&assignments.get(chatId)!==section.id)void assignCategory(chat,section.id);}:undefined}>
        <div className={styles.sectionHeader}>
          <h3><button type="button" className={styles.disclosure} aria-expanded={!closed}
            aria-controls={`sidebar-section-${section.key}`} onClick={()=>toggleSection(section.key)}>
            <svg aria-hidden="true" className={styles.chevron} width="13" height="13" viewBox="0 0 24 24" stroke="currentColor" strokeWidth="2" fill="none"><path d="m6 9 6 6 6-6"/></svg>
            <span className={styles.sectionName}>{section.label}</span>
            {unread>0 && <span className={styles.sectionBadge} aria-label={tr('Непрочитанные: {}',unread)} data-section-unread={unread}>{badgeText(unread)}</span>}
          </button></h3>
          {section.custom && <button type="button" className={styles.catalog} aria-label={tr('Управлять категориями')} title={tr('Управлять категориями')} onClick={onManage}>⋯</button>}
          {section.catalog && <button type="button" className={styles.catalog} aria-label={tr('Каталог каналов')} title={tr('Каталог каналов')} onClick={onCatalog}>＋</button>}
        </div>
        <div id={`sidebar-section-${section.key}`} className={styles.rows}>{visible.map(renderChat)}</div>
      </section>;
    })}
    {empty && <div className={styles.empty}>{filter==='all'?<>{tr('Чатов пока нет.')}<br/>{tr('Найди кого-нибудь через поиск.')}</>:tr('Нет чатов по выбранному фильтру')}</div>}
    {managing&&<CategoryManager state={categoryState} onClose={onCloseManager}/>}
    {moveChat&&<MoveCategoryDialog state={categoryState} chat={moveChat} assigned={assignments.get(moveChat.id)} onClose={()=>setMoveChatId(null)} onMove={async categoryId=>{if(assignments.get(moveChat.id)===(categoryId??undefined)||await assignCategory(moveChat,categoryId))setMoveChatId(null);}}/>}
    {menuChat && <ActionMenu key={menuChat.id} title={tr('Действия чата: {}',menuChat.name || tr('Пользователь'))} actions={actionsFor(menuChat)}
      compact={menu.compact} position={menu.position} onClose={()=>setMenu(null)} restoreFocusOnAction ignoreInitialBackdropClick={menu.fromLongPress}/>}
  </div>;
}

function current_chat_is_active(current, chat) {
  return current?.id === chat.id && current?.type === chat.type;
}