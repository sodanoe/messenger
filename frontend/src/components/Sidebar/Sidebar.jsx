import { tr, useLanguage } from '../../i18n';
import { useCallback, useEffect, useLayoutEffect, useRef, useState } from 'react';
import brand from '../../branding.json';
import { useSidebarBadges } from '../../hooks/useSidebarBadges';
import { readAppearance, applyAppearance, applyFontSize } from '../../utils/appearance';
import { isTouchLayout } from '../../utils/viewport';
import { createGroup } from '../../services/groups';
import ActionMenu from '../ActionMenu/ActionMenu';
import QuickNavigation from './QuickNavigation/QuickNavigation';
import useAppStore from '../../store/useAppStore';
import { api } from '../../services/api';
import { useBuildUpdate } from '../../hooks/useBuildUpdate';
import { migrateLegacyNotifications } from '../../services/notificationPreferences';
import { requestApplicationReload } from '../../services/appReload';
import { setDirectChatHidden } from '../../services/chats';
import { locateMessage } from '../../services/messages';
import { parseMessagePermalink } from '../../utils/messagePermalink';
import { Avatar } from '../PrivateImage';
import ChatList from './ChatList/ChatList';
import ChannelDirectory from './ChannelDirectory/ChannelDirectory';
import MentionInbox from './MentionInbox/MentionInbox';
import ThreadInbox from './ThreadInbox';
import SavedInbox from './SavedInbox';
import SearchPanel from './SearchPanel';
import ProfilePanel from './ProfilePanel';
import { ChevronLeft } from './SidebarIcons';
import { initials } from '../../utils/format';
import { getAvatarColor } from '../../utils/avatarColor';
import toast from 'react-hot-toast';
import styles from './Sidebar.module.css';

function SearchIcon() {
  return (
    <svg width="18" height="18" viewBox="0 0 24 24" fill="none" stroke="currentColor" strokeWidth="2" strokeLinecap="round" strokeLinejoin="round">
      <circle cx="11" cy="11" r="8" />
      <line x1="21" y1="21" x2="16.65" y2="16.65" />
    </svg>
  );
}

const FILTERS = [
  ['all', 'Все чаты'], ['unread', 'Непрочитанные'], ['direct', 'Личные диалоги'],
  ['channel', 'Каналы'], ['group', 'Группы'], ['archive', 'Архив'],
];
const QUICK_SCREENS = ['chats','mentions','threads','saved'];
const PROFILE_TITLES = {
  editProfile:'Редактировать профиль', settings:'Настройки', privacy:'Безопасность',
  about:'О приложении', sessions:'Активные сеансы', password:'Изменить пароль',
};
const PROFILE_SCREENS = ['profile',...Object.keys(PROFILE_TITLES)];
const isProfileChild=screen=>Object.hasOwn(PROFILE_TITLES,screen);
const profileParent=screen=>(screen==='sessions'||screen==='password')?'privacy':isProfileChild(screen)?'profile':'chats';

function FilterIcon() {
  return <svg width="19" height="19" viewBox="0 0 24 24" stroke="currentColor" strokeWidth="1.7" fill="none" strokeLinejoin="round"><path d="M4 5h16l-6 7v5l-4 2v-7z"/></svg>;
}
function PlusIcon() {
  return <svg width="20" height="20" viewBox="0 0 24 24" stroke="currentColor" strokeWidth="1.8" fill="none" strokeLinecap="round"><path d="M12 5v14M5 12h14"/></svg>;
}

export default function Sidebar({onOpenAdmin, onNavigateChat}) {
  useLanguage();
  const availableBuild = useBuildUpdate();
  const me = useAppStore(s => s.me);
  const chats = useAppStore(s => s.chats);
  const { setChats, setCurrentChat } = useAppStore.getState();

  const [screen, setScreen] = useState('chats');
  const sidebarRef=useRef(null);
  const previousScreen=useRef(screen);
  const profileScroll=useRef(new Map());
  const [filter, setFilter] = useState('all');
  const [categoryManagerOpen,setCategoryManagerOpen]=useState(false);
  const sessionVersion=useAppStore(s=>s.sessionVersion);
  const [menu,setMenu] = useState(null);
  const groupAction = useRef(null);
  const badges = useSidebarBadges(me?.id);
  useEffect(() => () => {groupAction.current?.abort();groupAction.current = null;},[]);
  useEffect(() => {
    if (!menu) return;
    function close() {setMenu(null);}
    window.addEventListener('resize',close);
    return () => window.removeEventListener('resize',close);
  },[menu]);

  const [appearance,setAppearance]=useState(readAppearance);
  const {theme,accent}=appearance;
  const setTheme=theme=>setAppearance(previous=>({...previous,theme}));
  const setAccent=accent=>setAppearance(previous=>({...previous,accent}));

  useEffect(() => { migrateLegacyNotifications(me,chats); }, [me,chats]);

  useEffect(() => {
    const { onlineIds } = useAppStore.getState();
    let active = true;
    api('/chats/', 'GET')
      .then(data => { if (active) setChats(data?.chats || [], onlineIds); })
      .catch(() => { if (active) toast.error(tr("Не удалось загрузить список чатов")); });
    return () => { active = false; };
  }, [setChats]);

  useEffect(() => {
    function onKey(e) {
      if(e.key!=='Escape'||e.defaultPrevented||e.isComposing||screen==='chats')return;
      // ProfileFrame consumes its own Escape before document listeners. If
      // focus has fallen to the page body, still go back exactly one level.
      if(PROFILE_SCREENS.includes(screen)){
        if((e.target===document.body||e.target===document.documentElement)&&
          !document.querySelector('[aria-modal="true"]')){
          e.preventDefault();
          setScreen(profileParent(screen));
        }
        return;
      }
      setScreen('chats');
    }
    document.addEventListener('keydown', onKey);
    return () => document.removeEventListener('keydown', onKey);
  }, [screen]);

  useLayoutEffect(()=>{
    const previous=previousScreen.current;
    previousScreen.current=screen;
    if(previous===screen)return;
    const sidebar=sidebarRef.current;
    if(!sidebar||!sidebar.getClientRects().length)return;
    const returning=PROFILE_SCREENS.includes(screen)&&profileParent(previous)===screen;
    if(returning){
      const content=sidebar.querySelector('[data-profile-content]');
      const scroll=profileScroll.current.get(screen)||0;
      if(content)content.scrollTop=scroll;
      const opener=sidebar.querySelector(`[data-profile-section="${previous}"]`);
      // Return the exact originating menu row (including Security → Sessions).
      if(opener)opener.focus();
      else sidebar.querySelector('[data-profile-back],[data-profile-menu]')?.focus({preventScroll:true});
      // Security is remounted (including credential inputs) on return. Its
      // lazy sections initially have less height, so scrollTop may clamp.
      // Restore once they settle, unless the user has started interacting.
      if(screen==='privacy'&&content&&scroll>0){
        const pending=()=>content.querySelector('[data-profile-deferred],[aria-busy="true"]');
        if(pending()){
          content.dataset.profileRestoring='';
          const events=['wheel','touchstart','pointerdown','keydown'];
          const observer=new MutationObserver(restore);
          const timeout=setTimeout(cancel,10000);
          function cancel(){
            observer.disconnect();clearTimeout(timeout);
            delete content.dataset.profileRestoring;
            events.forEach(event=>sidebar.removeEventListener(event,cancel,true));
          }
          function restore(){
            content.scrollTop=scroll;
            if(!pending())cancel();
          }
          events.forEach(event=>sidebar.addEventListener(event,cancel,{capture:true,passive:true}));
          observer.observe(content,{childList:true,subtree:true,attributes:true,attributeFilter:['aria-busy']});
          return cancel;
        }
      }
    }else if(isProfileChild(screen)){
      sidebar.querySelector('[data-profile-back]')?.focus({preventScroll:true});
    }else if(screen==='profile'){
      sidebar.querySelector('[data-profile-menu]')?.focus({preventScroll:true});
    }else if(screen==='chats'&&PROFILE_SCREENS.includes(previous)){
      sidebar.querySelector('[data-profile-menu]')?.focus({preventScroll:true});
    }
  },[screen]);

  useEffect(()=>{applyAppearance({theme,accent});},[theme,accent]);
  useEffect(()=>{applyFontSize(me?.font_size);},[me?.font_size]);
  useEffect(()=>()=>applyFontSize(null),[]);

  const openChatFromDirectory = useCallback(async (id, signal, messageTarget = null, expectedChatVersion = null) => {
    const { onlineIds, sessionVersion } = useAppStore.getState();
    const stale = () => signal.aborted || useAppStore.getState().sessionVersion !== sessionVersion ||
      (expectedChatVersion != null && useAppStore.getState().chatVersion !== expectedChatVersion);
    const data = await api('/chats/', 'GET', null, true, signal);
    if (stale()) return;
    setChats(data?.chats || [], onlineIds);
    let chat = useAppStore.getState().chats.find(item => item.id === id);
    if (!chat) throw new Error(tr("Чат недоступен. Обновите список."));
    if (chat.type === 'direct' && chat.hidden) {
      await setDirectChatHidden(id, false);
      if (stale()) return;
      chat = useAppStore.getState().chats.find(item => item.id === id);
      if (!chat) throw new Error(tr("Чат недоступен. Обновите список."));
    }
    setFilter('all');
    setCurrentChat(chat);
    if (messageTarget) useAppStore.getState().requestMessageJump(id, messageTarget.message_id, messageTarget.thread_root_id);
    setScreen('chats');
    onNavigateChat();
  }, [setChats, setCurrentChat, onNavigateChat]);

  useEffect(() => {
    if (!me?.id) return;
    let active;
    const consume = hash => {
      if (window.location.hash === hash) {
        history.replaceState(history.state, '', window.location.pathname + window.location.search);
      }
    };
    async function openLink() {
      active?.abort();
      const hash = window.location.hash;
      if (!hash.startsWith('#message/')) return;
      const link = parseMessagePermalink(hash);
      if (!link) { toast.error(tr("Сообщение недоступно")); consume(hash); return; }
      const controller = new AbortController();
      active = controller;
      const {sessionVersion, chatVersion} = useAppStore.getState();
      const obsolete = () => controller.signal.aborted || window.location.hash !== hash ||
        useAppStore.getState().sessionVersion !== sessionVersion;
      try {
        const location = await locateMessage(link.chatId, link.messageId, controller.signal);
        if (obsolete()) return;
        // A later manual chat selection wins over a slow link resolution.
        if (useAppStore.getState().chatVersion !== chatVersion) { consume(hash); return; }
        await openChatFromDirectory(link.chatId, controller.signal, location, chatVersion);
        if (!obsolete()) consume(hash);
      } catch (error) {
        if (obsolete()) return;
        if ([403, 404, 422].includes(error.status)) {
          toast.error(tr("Сообщение недоступно"));
          consume(hash);
        } else {
          toast.error(tr("Не удалось открыть ссылку. Обновите страницу для повторной попытки."));
        }
      }
    }
    openLink();
    window.addEventListener('hashchange', openLink);
    return () => {active?.abort(); window.removeEventListener('hashchange', openLink);};
  }, [me?.id, openChatFromDirectory]);


  function updateApplication() {
    if (availableBuild) requestApplicationReload(availableBuild);
  }

  function navigate(next) {
    if(PROFILE_SCREENS.includes(screen)&&isProfileChild(next)&&profileParent(next)===screen){
      profileScroll.current.set(screen,sidebarRef.current?.querySelector('[data-profile-content]')?.scrollTop||0);
    }
    if(!PROFILE_SCREENS.includes(next))profileScroll.current.clear();
    setMenu(null);
    setScreen(next);
  }
  function openMenu(event, kind) {
    if (menu?.kind === kind) {setMenu(null);return;}
    const rect=event.currentTarget.getBoundingClientRect();
    const bottom=(window.visualViewport?.offsetTop || 0)+(window.visualViewport?.height || window.innerHeight);
    setMenu({kind,compact:isTouchLayout(),position:{
      left:Math.max(8,Math.min(rect.right-212,window.innerWidth-220)),
      top:Math.max(8,Math.min(rect.bottom,bottom-280)),
    }});
  }
  async function newGroup() {
    if (groupAction.current) return;
    const name=prompt(tr('Название группы:'));
    if (!name?.trim()) return;
    const controller=new AbortController();groupAction.current=controller;
    const {sessionVersion,chatVersion}=useAppStore.getState();
    try {
      const group=await createGroup(name.trim());
      const live=useAppStore.getState();
      if (!controller.signal.aborted && live.sessionVersion===sessionVersion && live.chatVersion===chatVersion) {
        await openChatFromDirectory(group.id,controller.signal,null,chatVersion);
      }
    } catch (error) {
      if (!controller.signal.aborted && useAppStore.getState().sessionVersion===sessionVersion) toast.error(error.message);
    } finally {if (groupAction.current===controller) groupAction.current=null;}
  }
  function renderMenu() {
    if (!menu) return null;
    const filtering=menu.kind==='filter';
    const actions=filtering ? FILTERS.map(([value,label])=>({key:value,label:tr(label),icon:filter===value?'✓':'',selected:filter===value,run:()=>{setFilter(value);setScreen('chats');}})) : [
      {key:'direct',label:tr('Новый диалог'),icon:'@',run:()=>navigate('search')},
      {key:'group',label:tr('Создать закрытую группу'),icon:'＋',run:newGroup},
      {key:'channel',label:tr('Создать канал'),icon:'#',run:()=>navigate('channel-create')},
      {key:'catalog',label:tr('Каталог каналов'),icon:'#',run:()=>navigate('channels')},
      {key:'categories',label:tr('Категории чатов'),icon:'▤',run:()=>{setScreen('chats');setCategoryManagerOpen(true);}},
    ];
    return <ActionMenu key={menu.kind} title={tr(filtering?'Фильтр чатов':'Создать')} actions={actions}
      compact={menu.compact} position={menu.position} onClose={()=>setMenu(null)} restoreFocusOnAction/>;
  }

  // ─── Хедер ───────────────────────────────────────────────
  function renderHeader() {
    const profile=PROFILE_SCREENS.includes(screen);
    const child=isProfileChild(screen);
    const quick=QUICK_SCREENS.includes(screen);
    const title=child?tr(PROFILE_TITLES[screen]):null;
    const backTarget=profileParent(screen);
    return (
      <div className={`${styles.header} ${quick?styles.compactHeader:''} ${child?styles.profileHeader:''}`} data-profile-header={profile||undefined}>
        {child?<button type="button" className={styles.subHeader} data-profile-back="" onClick={()=>navigate(backTarget)}
          aria-label={`${title} — ${tr(backTarget==='privacy'?'Назад к безопасности':'Назад к профилю')}`} title={title}>
          <span className={styles.subHeaderBack} aria-hidden="true"><ChevronLeft /></span>
          <span className={styles.subHeaderTitle}>{title}</span>
        </button>:<span className={styles.title}>{profile?tr('Профиль'):brand.name}</span>}
        {!child&&<button
          className={`${styles.searchBtn} ${screen === 'search' ? styles.active : ''}`}
          onClick={() => navigate('search')}
          title={tr("Поиск")}
        >
          <SearchIcon />
        </button>}
        {quick && <>
          <button type="button" className={`${styles.searchBtn} ${filter!=='all'?styles.activeFilter:''}`}
            title={tr('Фильтр чатов')} aria-label={tr('Фильтр чатов')} aria-haspopup="dialog"
            aria-expanded={menu?.kind==='filter'} aria-description={tr(FILTERS.find(([key])=>key===filter)?.[1]||'Все чаты')}
            data-filter-active={filter!=='all'||undefined} onClick={event=>openMenu(event,'filter')}><FilterIcon/></button>
          <button type="button" className={styles.searchBtn} title={tr('Создать')} aria-label={tr('Создать')}
            aria-haspopup="dialog" aria-expanded={menu?.kind==='create'} onClick={event=>openMenu(event,'create')}><PlusIcon/></button>
        </>}
        <button
          className={`${styles.myAvatarBtn} ${profile ? styles.active : ''}`}
          onClick={() => navigate(profile ? 'chats' : 'profile')}
          title={tr("Профиль")} data-profile-menu=""
        >
          <div className={styles.myAvatar} style={!me?.avatar_url ? { background: getAvatarColor(me?.username) } : {}}>
            <Avatar path={me?.avatar_url}>{initials(me?.username || '?')}</Avatar>
          </div>
        </button>
      </div>
    );
  }

  // ─── Экраны ──────────────────────────────────────────────
  if (QUICK_SCREENS.includes(screen)) {
    return <aside ref={sidebarRef} className={`${styles.sidebar} sidebar`}>
      {renderHeader()}
      <QuickNavigation screen={screen} onSelect={navigate} badges={badges}/>
      {screen==='chats' && <div className={styles.chatListContainer}>
        <ChatList key={sessionVersion+':'+(me?.id??'guest')} managing={categoryManagerOpen} onManage={()=>setCategoryManagerOpen(true)} onCloseManager={()=>setCategoryManagerOpen(false)} chats={chats || []} filter={filter} mentions={badges.mentions} onCatalog={()=>navigate('channels')}/>
      </div>}
      {screen==='threads' && <ThreadInbox key="threads" onClose={()=>navigate('chats')} onOpen={(item,signal)=>
        openChatFromDirectory(item.chat_id,signal,{message_id:item.last_message_id,thread_root_id:item.root_id})}/>}
      {screen==='mentions' && <MentionInbox key="mentions" onClose={()=>navigate('chats')} onOpen={(item,signal)=>openChatFromDirectory(item.chat_id,signal,item)}/>}
      {screen==='saved' && <SavedInbox key="saved" onClose={()=>navigate('chats')} onOpen={(item,signal)=>openChatFromDirectory(item.chat_id,signal,item)}/>}
      {screen==='chats' && availableBuild && <button type="button" className={styles.updateNotice}
        aria-label={tr('Обновить приложение')} onClick={updateApplication}>
        <span aria-hidden="true">↻</span><strong>{tr('Доступно обновление')}</strong><small>v{availableBuild.version}</small>
      </button>}
      {renderMenu()}
    </aside>;
  }

  if (screen === 'channels' || screen === 'channel-create') {
    return <aside className={`${styles.sidebar} sidebar`}><ChannelDirectory key={screen} initialCreate={screen==='channel-create'} onClose={()=>navigate('chats')} onOpen={openChatFromDirectory} /></aside>;
  }

  if (screen === 'search') {
    return <SearchPanel onClose={() => setScreen('chats')} onOpenChat={openChatFromDirectory} />;
  }

  return <ProfilePanel screen={screen} setScreen={navigate} onBack={()=>navigate(profileParent(screen))} sidebarRef={sidebarRef} theme={theme} setTheme={setTheme} accent={accent} setAccent={setAccent} header={renderHeader()} onOpenAdmin={onOpenAdmin} />;
}
