import { tr, useLanguage, setLanguage } from '../../i18n';
import { ACCENTS, FONT_SIZES, fontSize } from '../../utils/appearance';
import TemporaryDndSettings from './TemporaryDndSettings';
import ScheduledDndSettings from './ScheduledDndSettings';
import BackgroundPushSettings from './BackgroundPushSettings';
import { lazy, Suspense, useId, useLayoutEffect, useRef, useState, useSyncExternalStore } from 'react';
import { notificationLevel } from '../../utils/notificationPreferences';
import { setAccountNotifications } from '../../services/notificationPreferences';
import { useNotificationPermission } from '../../hooks/useNotifications';
import { api, IMAGE_ACCEPT, isImageUpload, logoutSession, uploadAvatar } from '../../services/api';
import useAppStore from '../../store/useAppStore';
import RecoveryNotice from './RecoveryNotice';
import DeferredBoundary from '../DeferredBoundary';
import { requestApplicationReload } from '../../services/appReload';
import { Avatar } from '../PrivateImage';
import { initials } from '../../utils/format';
import { getAvatarColor } from '../../utils/avatarColor';
import { ChevronRight } from './SidebarIcons';
import ActionMenu from '../ActionMenu/ActionMenu';
import { isTouchLayout } from '../../utils/viewport';
import { createProfileMutationGate, profileChanged, profileValues } from '../../utils/profileEditing';
import toast from 'react-hot-toast';
import styles from './Sidebar.module.css';

const PasswordChangePanel = lazy(() => import('./PasswordChangePanel'));
const TotpPanel = lazy(() => import('./TotpPanel'));
const PersonalRecoveryPanel = lazy(() => import('./PersonalRecoveryPanel'));
const BlockedUsersPanel = lazy(() => import('./BlockedUsersPanel'));
const AboutPanel = lazy(() => import('./AboutPanel'));
const SessionsPanel = lazy(() => import('./SessionsPanel'));

function DeferredPanel({children}) {
  const fallback = <div role="alert" className={styles.deferredPanel}>
    <p>{tr("Не удалось загрузить раздел. Обновите приложение и попробуйте снова.")}</p>
    <button className={styles.saveBtn} type="button" onClick={() => requestApplicationReload()}>{tr("Обновить приложение")}</button>
  </div>;
  return <DeferredBoundary fallback={fallback}>
    <Suspense fallback={<p role="status" data-profile-deferred="" className={styles.deferredPanel}>{tr("Загрузка…")}</p>}>
      {children}
    </Suspense>
  </DeferredBoundary>;
}

// Keep the fixed header outside the only scrolling surface. A keyed content
// pane starts each child at the top without remounting ProfilePanel state or
// delaying the Back control until a lazy panel resolves.
function ProfileFrame({header,screen,onBack,sidebarRef,children}) {
  return <aside ref={sidebarRef} className={`${styles.sidebar} sidebar`} data-profile-screen={screen}
    onKeyDown={event=>{
      if(event.key!=='Escape'||event.defaultPrevented||event.nativeEvent.isComposing||
        event.target.closest?.('[role="dialog"]'))return;
      event.preventDefault();
      event.stopPropagation();
      onBack();
    }}>
    {header}
    <div key={screen} className={`${styles.panel} ${styles.profileContent}`} data-profile-content="">{children}</div>
  </aside>;
}

// These notices are informational, not actionable. Repeated photo operations
// replace the previous notice instead of covering the narrow form in a stack.
const profileToastOptions={id:'profile-write',style:{pointerEvents:'none'}};
const profileMutation=createProfileMutationGate(()=>{
  useAppStore.getState().syncSession();
  const state=useAppStore.getState();
  return {session:state.sessionVersion,userId:state.me?.id};
});

export default function ProfilePanel({ screen, setScreen, onBack, theme, setTheme, accent, setAccent, header, onOpenAdmin, sidebarRef }) {
  const language = useLanguage();
  const me = useAppStore(s => s.me);
  const isAdmin = useAppStore(s => s.isAdmin);
  const { setMe } = useAppStore.getState();
  const fileInputRef = useRef(null);
  const nameId=useId(),statusId=useId();
  const sessionVersion=useAppStore(s=>s.sessionVersion);
  const identity={session:sessionVersion,userId:me?.id};
  const profileBusy=useSyncExternalStore(profileMutation.subscribe,()=>profileMutation.busy(identity));
  const [photoMenu,setPhotoMenu]=useState(null);
  const cameraRef=useRef(null),previousBusy=useRef(profileBusy);
  const mounted=useRef(false),screenRef=useRef(screen),editVisit=useRef(0);
  useLayoutEffect(()=>{mounted.current=true;return()=>{mounted.current=false;};},[]);
  useLayoutEffect(()=>{screenRef.current=screen;},[screen]);
  useLayoutEffect(()=>{
    const prior=previousBusy.current;
    previousBusy.current=profileBusy;
    // The disabled camera may lose focus while a native file picker/upload
    // completes. Restore only if the user has not moved to another control.
    if(prior==='avatar'&&!profileBusy&&screen==='editProfile'&&document.activeElement===document.body)
      cameraRef.current?.focus({preventScroll:true});
  },[profileBusy,screen]);

  const notifications = notificationLevel(me);
  const {permission,requestPermission} = useNotificationPermission();
  const [notificationBusy, setNotificationBusy] = useState(false);
  const [presenceBusy, setPresenceBusy] = useState(false);
  const [editName, setEditName] = useState('');
  const [editStatus, setEditStatus] = useState('');
  function openEditProfile() {
    editVisit.current+=1;
    setPhotoMenu(null);
    setEditName(me?.username || '');
    setEditStatus(me?.status || '');
    setScreen('editProfile');
  }

  const values=profileValues(isAdmin?me?.username:editName,editStatus);
  const dirty=profileChanged(me,values);

  function openPhotoMenu(event){
    if(profileBusy||!me?.id)return;
    if(photoMenu){setPhotoMenu(null);return;}
    const rect=event.currentTarget.getBoundingClientRect();
    event.currentTarget.focus({preventScroll:true});
    setPhotoMenu({compact:isTouchLayout(),position:{
      top:rect.bottom+4,left:Math.max(8,Math.min(rect.left,window.innerWidth-220)),
    }});
  }

  async function handleAvatarChange(e) {
    const file = e.target.files?.[0];
    e.target.value = '';
    if (!file) return;
    const task=profileMutation.begin('avatar',identity);
    if(!task)return;
    try {
      if(!file.size||!isImageUpload(file)){
        toast.error(tr("Выберите непустое изображение поддерживаемого формата"),profileToastOptions);
        return;
      }
      const data = await uploadAvatar(file);
      if(!task.isCurrent())return;
      if(!Number.isSafeInteger(data?.id)||data.id<1||typeof data.url!=='string'||!data.url.startsWith('/media/avatars/users/'))
        throw new Error(tr("Некорректный ответ сервера"));
      const live=useAppStore.getState().me;
      setMe({...live,avatar_url:data.url,avatar_id:data.id});
      toast.success(tr("Аватар обновлён"),profileToastOptions);
    } catch (err) {
      if(task.isCurrent())toast.error(err.code==="GIF_ANIMATION_LIMIT"?err.message:[400,415].includes(err.status)?tr("Не удалось прочитать изображение"):
        err.status===413?tr("Файл слишком большой"):err.message,profileToastOptions);
    } finally {task.finish();}
  }

  async function deleteAvatar() {
    const avatarId=me?.avatar_id;
    if (!avatarId || profileBusy) return;
    const task=profileMutation.begin('avatar',identity);
    if(!task)return;
    let deleted=false;
    try {
      if(!confirm(tr("Удалить текущее фото профиля?"))||!task.isCurrent())return;
      await api('/users/me/avatar/' + avatarId, 'DELETE');
      if(!task.isCurrent())return;
      deleted=true;
      const live=useAppStore.getState().me;
      if(live.avatar_id===avatarId)setMe({...live,avatar_url:null,avatar_id:null});
      // The server can expose the previous avatar from history. Never delete
      // any additional record, and obtain the authoritative current profile.
      const current=await api('/users/me');
      if(!task.isCurrent())return;
      if(current?.id!==identity.userId)throw new Error(tr("Некорректный ответ сервера"));
      setMe(current);
      toast.success(tr("Фото профиля удалено"),profileToastOptions);
    } catch (error) {
      if(task.isCurrent())toast.error(deleted?tr("Фото удалено, не удалось обновить профиль"):error.message,profileToastOptions);
    } finally {task.finish();}
  }

  async function saveProfile() {
    if(!dirty||profileBusy)return;
    const task=profileMutation.begin('profile',identity);
    if(!task)return;
    const visit=editVisit.current;
    try {
      const result=await api('/users/me', 'PATCH', values);
      if(!task.isCurrent())return;
      if(result?.id!==identity.userId)throw new Error(tr("Некорректный ответ сервера"));
      setMe(result);
      toast.success(tr("Сохранено"),profileToastOptions);
      // A late save updates the authorized account, not the current screen.
      if(mounted.current&&screenRef.current==='editProfile'&&visit===editVisit.current)setScreen('profile');
    } catch (e) {
      if(task.isCurrent())toast.error(e.status===409?tr("Имя уже занято"):
        e.status===422?tr("Проверьте имя и статус"):tr(e.message),profileToastOptions);
    } finally {task.finish();}
  }

  async function changeFontSize(value) {
    const task=profileMutation.begin('appearance',identity);
    if(!task)return;
    try {
      const result=await api('/users/me/appearance','PATCH',{font_size:value});
      if(!task.isCurrent())return;
      if(!Object.hasOwn(FONT_SIZES,result?.font_size))throw new Error(tr("Некорректный ответ сервера"));
      setMe({...useAppStore.getState().me,font_size:result.font_size});
    } catch (error) {
      if(task.isCurrent())toast.error(error.message,profileToastOptions);
    } finally {task.finish();}
  }

  async function changeNotificationLevel(level) {
    if (!me?.id || notificationBusy) return;
    setNotificationBusy(true);
    try { await setAccountNotifications(level); }
    catch (error) { toast.error(error.message); }
    finally { setNotificationBusy(false); }
  }

  async function toggleLastSeen() {
    if (!me || presenceBusy) return;
    const session = useAppStore.getState().sessionVersion;
    setPresenceBusy(true);
    try {
      const data = await api('/users/me/presence', 'PATCH', {show_last_seen: me.show_last_seen === false});
      const state = useAppStore.getState();
      if (state.sessionVersion === session && state.me?.id === me.id) {
        setMe({...state.me, show_last_seen:data.show_last_seen});
      }
    } catch (error) {
      toast.error(error.message);
    } finally { setPresenceBusy(false); }
  }

  function renderProfileSummary() {
    return <button type="button" className={styles.profileCard} data-profile-section="editProfile" onClick={openEditProfile}>
      <span className={styles.profileAvatar} style={!me?.avatar_url ? {background:getAvatarColor(me?.username)} : {}}>
        <Avatar path={me?.avatar_url}>{initials(me?.username || '?')}</Avatar>
      </span>
      <span className={styles.profileName}>{me?.username}</span>
      <span className={styles.profileUsername}>@{me?.username}</span>
      {me?.status && <span className={styles.profileUsername}>{me.status}</span>}
      <span className={styles.profileOnlineBadge}>{tr("В сети")}</span>
      <span className={styles.profileEditAction}>{tr("Редактировать профиль")} <span aria-hidden="true"><ChevronRight /></span></span>
    </button>;
  }

  function renderEditAvatar(){
    const cameraLabel=tr(me?.avatar_url?"Сменить фото":"Добавить фото");
    return <div className={styles.profilePhotoEditor}>
      <div className={styles.profilePhotoWrap}>
        <div className={styles.editAvatar} style={!me?.avatar_url?{background:getAvatarColor(me?.username)}:{}}>
          <Avatar path={me?.avatar_url}>{initials(me?.username||'?')}</Avatar>
        </div>
        <button ref={cameraRef} type="button" className={styles.profileCamera} data-profile-camera="" aria-label={cameraLabel} title={cameraLabel}
          aria-haspopup="dialog" aria-expanded={Boolean(photoMenu)} disabled={Boolean(profileBusy)||!me?.id} onClick={openPhotoMenu}>
          <svg width="22" height="22" viewBox="0 0 24 24" fill="none" stroke="currentColor" strokeWidth="1.8" strokeLinecap="round" strokeLinejoin="round" aria-hidden="true">
            <path d="M4 7h3l2-3h6l2 3h3a2 2 0 0 1 2 2v10a2 2 0 0 1-2 2H4a2 2 0 0 1-2-2V9a2 2 0 0 1 2-2z"/><circle cx="12" cy="14" r="4"/>
          </svg>
        </button>
      </div>
      <input ref={fileInputRef} type="file" accept={IMAGE_ACCEPT} aria-label={tr("Фото профиля")} hidden disabled={Boolean(profileBusy)} onChange={handleAvatarChange}/>
      {profileBusy==='avatar'&&<small role="status">{tr("Загрузка…")}</small>}
      {photoMenu&&<ActionMenu title={tr("Фото профиля")} {...photoMenu} onClose={()=>setPhotoMenu(null)} restoreFocusOnAction
        actions={[
          {key:'upload',label:tr("Загрузить новое"),icon:'↑',run:()=>fileInputRef.current?.click()},
          ...(me?.avatar_id?[{key:'delete',label:tr("Удалить"),icon:'⌫',danger:true,run:deleteAvatar}]:[]),
        ]}/>}
    </div>;
  }

  if (screen === 'profile') {
    return (
      <ProfileFrame {...{header,screen,onBack,sidebarRef}}>
          {renderProfileSummary()}
          <RecoveryNotice />
          <div className={styles.profileMenu}>
            <div className={styles.profileSection}>
              <button type="button" className={styles.menuRow} data-profile-section="settings" onClick={() => setScreen('settings')}>
                <span className={styles.menuRowIcon}>
                  <svg width="18" height="18" viewBox="0 0 24 24" fill="none" stroke="currentColor" strokeWidth="2" strokeLinecap="round" strokeLinejoin="round">
                    <circle cx="12" cy="12" r="3" />
                    <path d="M19.4 15a1.65 1.65 0 0 0 .33 1.82l.06.06a2 2 0 0 1-2.83 2.83l-.06-.06a1.65 1.65 0 0 0-1.82-.33 1.65 1.65 0 0 0-1 1.51V21a2 2 0 0 1-4 0v-.09A1.65 1.65 0 0 0 9 19.4a1.65 1.65 0 0 0-1.82.33l-.06.06a2 2 0 0 1-2.83-2.83l.06-.06A1.65 1.65 0 0 0 4.68 15a1.65 1.65 0 0 0-1.51-1H3a2 2 0 0 1 0-4h.09A1.65 1.65 0 0 0 4.6 9a1.65 1.65 0 0 0-.33-1.82l-.06-.06a2 2 0 0 1 2.83-2.83l.06.06A1.65 1.65 0 0 0 9 4.68a1.65 1.65 0 0 0 1-1.51V3a2 2 0 0 1 4 0v.09a1.65 1.65 0 0 0 1 1.51 1.65 1.65 0 0 0 1.82-.33l.06-.06a2 2 0 0 1 2.83 2.83l-.06.06A1.65 1.65 0 0 0 19.4 9a1.65 1.65 0 0 0 1.51 1H21a2 2 0 0 1 0 4h-.09a1.65 1.65 0 0 0-1.51 1z" />
                  </svg>
                </span>
                <div className={styles.menuRowBody}>
                  <div className={styles.menuRowLabel}>{tr("Настройки")}</div>
                  <div className={styles.menuRowSub}>{tr("Тема, уведомления, язык")}</div>
                </div>
                <span className={styles.menuRowChevron}><ChevronRight /></span>
              </button>
              <button type="button" className={styles.menuRow} data-profile-section="privacy" onClick={() => setScreen('privacy')}>
                <span className={styles.menuRowIcon}>
                  <svg width="18" height="18" viewBox="0 0 24 24" fill="none" stroke="currentColor" strokeWidth="2" strokeLinecap="round" strokeLinejoin="round">
                    <path d="M12 22s8-4 8-10V5l-8-3-8 3v7c0 6 8 10 8 10z" />
                  </svg>
                </span>
                <div className={styles.menuRowBody}>
                  <div className={styles.menuRowLabel}>{tr("Безопасность")}</div>
                  <div className={styles.menuRowSub}>{tr("Пароль, сеансы и блокировки")}</div>
                </div>
                <span className={styles.menuRowChevron}><ChevronRight /></span>
              </button>
              <button type="button" className={styles.menuRow} data-profile-section="about" onClick={() => setScreen('about')}>
                <span className={styles.menuRowIcon}>
                  <svg width="18" height="18" viewBox="0 0 24 24" fill="none" stroke="currentColor" strokeWidth="2" strokeLinecap="round" aria-hidden="true">
                    <circle cx="12" cy="12" r="10"/><path d="M12 11v5m0-8h.01"/>
                  </svg>
                </span>
                <div className={styles.menuRowBody}>
                  <div className={styles.menuRowLabel}>{tr("О приложении")}</div>
                  <div className={styles.menuRowSub}>{tr("Версия и история изменений")}</div>
                </div>
                <span className={styles.menuRowChevron}><ChevronRight /></span>
              </button>
            </div>
            {isAdmin && (
              <div className={styles.profileSection}>
                <button type="button" className={styles.menuRow} onClick={onOpenAdmin}>
                  <span className={styles.menuRowIcon} style={{ color: '#F2D900' }}>
                    <svg width="18" height="18" viewBox="0 0 24 24" fill="none" stroke="currentColor" strokeWidth="2" strokeLinecap="round" strokeLinejoin="round">
                      <path d="M2 4l3 12h14l3-12-6 5-4-7-4 7-6-5zm3 16h14" />
                    </svg>
                  </span>
                  <div className={styles.menuRowBody}>
                    <div className={styles.menuRowLabel}>{tr("Админ-панель")}</div>
                    <div className={styles.menuRowSub}>{tr("Управление сервером, пользователями и интеграциями")}</div>
                  </div>
                  <span className={styles.menuRowChevron}><ChevronRight /></span>
                </button>
              </div>
            )}
            <div className={styles.profileSection}>
              <button type="button" className={`${styles.menuRow} ${styles.menuRowDanger}`} onClick={() => logoutSession().catch(() => toast.error(tr("Вы вышли на устройстве. Сервер не подтвердил выход.")))}>
                <span className={styles.menuRowIcon}>
                  <svg width="18" height="18" viewBox="0 0 24 24" fill="none" stroke="currentColor" strokeWidth="2" strokeLinecap="round" strokeLinejoin="round">
                    <path d="M9 21H5a2 2 0 0 1-2-2V5a2 2 0 0 1 2-2h4" />
                    <polyline points="16 17 21 12 16 7" />
                    <line x1="21" y1="12" x2="9" y2="12" />
                  </svg>
                </span>
                <div className={styles.menuRowBody}><div className={styles.menuRowLabel}>{tr("Выйти из аккаунта")}</div></div>
                <span className={styles.menuRowChevron}><ChevronRight /></span>
              </button>
            </div>
          </div>
      </ProfileFrame>
    );
  }

  if (screen === 'password') {
    return <ProfileFrame {...{header,screen,onBack,sidebarRef}}>
      <DeferredPanel><PasswordChangePanel key={`${sessionVersion}:${me?.id}`}/></DeferredPanel>
    </ProfileFrame>;
  }

  if (screen === 'sessions') {
    return <ProfileFrame {...{header,screen,onBack,sidebarRef}}>
      <DeferredPanel><SessionsPanel key={`${sessionVersion}:${me?.id}`}/></DeferredPanel>
    </ProfileFrame>;
  }

  if (screen === 'about') {
    return <ProfileFrame {...{header,screen,onBack,sidebarRef}}>
      <DeferredPanel><AboutPanel /></DeferredPanel>
    </ProfileFrame>;
  }

  if (screen === 'editProfile') {
    return (
      <ProfileFrame {...{header,screen,onBack,sidebarRef}}>
          <div className={styles.subContent}>
              {renderEditAvatar()}
              <div className={styles.fieldGroup}>
                <label className={styles.fieldLabel} htmlFor={nameId}>{tr("Имя")}</label>
                <input id={nameId} className={styles.fieldInput} maxLength={64} disabled={isAdmin||profileBusy==='profile'} value={editName} onChange={(e) => setEditName(e.target.value)} placeholder={tr("Введи имя")} />
                <span className={styles.fieldHint}>{tr("Видно собеседникам")}</span>
              </div>
              <div className={styles.fieldGroup}>
                <label className={styles.fieldLabel} htmlFor={statusId}>{tr("Статус")}</label>
                <input id={statusId} className={styles.fieldInput} maxLength={160} disabled={profileBusy==='profile'} value={editStatus} onChange={(e) => setEditStatus(e.target.value)} placeholder={tr("Что делаешь?")} />
                <span className={styles.fieldHint}>{tr("Видно собеседникам")}</span>
              </div>
              <button type="button" className={styles.saveBtn} disabled={!dirty||Boolean(profileBusy)} aria-busy={profileBusy==='profile'} onClick={saveProfile}>{tr("Сохранить")}</button>
          </div>
      </ProfileFrame>
    );
  }

  if (screen === 'settings') {
    const themes = [
      { id: 'system', label: tr("Системная") },
      { id: 'dark', label: tr("Тёмная") },
      { id: 'light', label: tr("Светлая") },
    ];
    return (
      <ProfileFrame {...{header,screen,onBack,sidebarRef}}>
          <div className={`${styles.subContent} ${styles.settingsForm}`}>
              <div className={styles.fieldGroup}>
                <div className={styles.fieldLabel}>{tr("Тема")}</div>
                <div className={styles.themeRow}>
                  {themes.map((t) => (
                    <button type="button" key={t.id} className={styles.themeOption} aria-pressed={theme===t.id} onClick={() => setTheme(t.id)}>
                      <div className={`${styles.themeCircle} ${theme === t.id ? styles.selected : ''}`} data-theme-choice={t.id}>
                        {theme === t.id && <div className={styles.themeCheck}>✓</div>}
                      </div>
                      <span className={`${styles.themeLabel} ${theme === t.id ? styles.selected : ''}`}>{t.label}</span>
                    </button>
                  ))}
                </div>
              </div>
              <div className={styles.fieldGroup}>
                <div className={styles.fieldLabel}>{tr('Цветовой акцент')}</div>
                <div className={styles.accentGrid} role="group" aria-label={tr('Цветовой акцент')}>
                  {Object.entries(ACCENTS).map(([id,palette])=><button type="button" className={styles.accentOption} key={id}
                    aria-pressed={accent===id} aria-label={tr(palette.label)} title={tr(palette.label)} onClick={()=>setAccent(id)}>
                    <span className={styles.accentSwatch} style={{'--swatch-light':palette.light,'--swatch-dark':palette.dark}} aria-hidden="true">{accent===id?'✓':''}</span>
                    <span>{tr(palette.label).split(' (')[0]}</span>
                  </button>)}
                </div>
                <span className={styles.fieldHint}>{tr('Акцент применяется сразу и не зависит от темы.')}</span>
              </div>
              <div className={styles.fieldGroup}>
                <label className={styles.fieldLabel} htmlFor="settings-font-size">{tr("Размер текста")}</label>
                <select className={styles.language} id="settings-font-size" value={fontSize(me?.font_size)}
                  aria-busy={profileBusy==="appearance"} disabled={!me?.id || Boolean(profileBusy)} onChange={event=>changeFontSize(event.target.value)}>
                  {Object.entries(FONT_SIZES).map(([id,label])=><option key={id} value={id}>{tr(label)}</option>)}
                </select>
                <span className={styles.fieldHint}>{tr("На всех устройствах аккаунта.")}</span>
              </div>
              <div className={styles.fieldGroup}>
                <div className={styles.fieldLabel}>{tr("Уведомления")}</div>
                <div className={styles.settingField}>
                  <label className={styles.settingLabel} htmlFor="notification-mode">{tr("Режим уведомлений")}</label>
                  <select className={styles.language} id="notification-mode" value={notifications}
                    disabled={!me?.id || notificationBusy} onChange={event => changeNotificationLevel(event.target.value)}>
                    <option value="all">{tr("Все сообщения")}</option>
                    <option value="mentions">{tr("Личные сообщения и упоминания")}</option>
                    <option value="off">{tr("Отключены")}</option>
                  </select>
                </div>
                <div className={styles.fieldHint}>{tr("На всех устройствах. Беззвучные чаты не уведомляют; непрочитанные сохраняются.")}</div>
                <TemporaryDndSettings />
                <ScheduledDndSettings key={`${sessionVersion}:${me?.id}`}/>
                <div className={styles.settingField}>
                  <span className={styles.settingLabel}>{tr("Браузерные уведомления")}</span>
                  {permission === 'default' ? <button className={styles.permissionBtn} type="button" onClick={requestPermission}>{tr("Разрешить")}</button>
                    : <span className={styles.permissionState}>{tr(permission === 'granted' ? "Разрешены" : permission === 'denied' ? "Запрещены браузером" : "Недоступны")}</span>}
                </div>
                <div className={styles.fieldHint}>{tr(permission === 'denied' ? "Разрешение можно изменить в настройках сайта в браузере." : "Только для этого браузера, пока приложение открыто.")}</div>
                <BackgroundPushSettings key={`${sessionVersion}:${me?.id}`}/>
              </div>
              <div className={styles.fieldGroup}>
                <label className={styles.fieldLabel} htmlFor="settings-language">{tr("Язык")}</label>
                <div className={styles.settingField}>
                  <select className={styles.language} id="settings-language" value={language}
                    onChange={event => setLanguage(event.target.value)}>
                    <option value="ru" lang="ru">Русский</option>
                    <option value="en" lang="en">English</option>
                  </select>
                </div>
              </div>
          </div>
      </ProfileFrame>
    );
  }

  if (screen === 'privacy') {
    return <ProfileFrame {...{header,screen,onBack,sidebarRef}}>
      <div className={styles.subContent}>
        <section className={styles.securitySection} data-security-part="privacy" aria-label={tr('Приватность')}>
          <h3 className={styles.securitySectionTitle}>{tr('Приватность')}</h3>
          <button type="button" className={styles.privacyToggle} role="switch" aria-checked={me?.show_last_seen !== false}
            disabled={!me || presenceBusy} aria-label={tr("Показывать время последней активности")} onClick={toggleLastSeen}>
            <span><strong>{tr("Показывать время последней активности")}</strong>
              <small>{tr("Контакты видят, когда вы были в сети. Онлайн-статус остаётся видимым.")}</small></span>
            <span className={`${styles.toggle} ${me?.show_last_seen !== false ? styles.on : styles.off}`} aria-hidden="true">
              <span className={styles.toggleKnob} />
            </span>
          </button>
        </section>
        <section className={styles.securitySection} data-security-part="password" aria-label={tr('Пароль')}>
          <h3 className={styles.securitySectionTitle}>{tr('Пароль')}</h3>
          <button type="button" className={`${styles.menuRow} ${styles.securityNavRow}`} data-profile-section="password" onClick={()=>setScreen('password')}>
            <span className={styles.menuRowIcon} aria-hidden="true">
              <svg width="18" height="18" viewBox="0 0 24 24" fill="none" stroke="currentColor" strokeWidth="1.7" strokeLinecap="round" strokeLinejoin="round">
                <rect x="4" y="11" width="16" height="10" rx="2"/><path d="M8 11V7a4 4 0 0 1 8 0v4M12 15v2"/>
              </svg>
            </span>
            <span className={styles.menuRowBody}><span className={styles.menuRowLabel}>{tr('Изменить пароль')}</span></span>
            <span className={styles.menuRowChevron} aria-hidden="true"><ChevronRight /></span>
          </button>
          {!me?.can_manage_roles&&<DeferredPanel><PersonalRecoveryPanel key={`${sessionVersion}:${me?.id}`}/></DeferredPanel>}
        </section>
        <DeferredPanel><TotpPanel key={`${sessionVersion}:${me?.id}`}/></DeferredPanel>
        <section className={styles.securitySection} data-security-part="sessions" aria-label={tr('Сеансы')}>
          <h3 className={styles.securitySectionTitle}>{tr('Сеансы')}</h3>
          <button type="button" className={`${styles.menuRow} ${styles.securityNavRow}`} data-profile-section="sessions" onClick={()=>setScreen('sessions')}>
            <span className={styles.menuRowIcon} aria-hidden="true">
              <svg width="18" height="18" viewBox="0 0 24 24" fill="none" stroke="currentColor" strokeWidth="1.7" strokeLinecap="round"><rect x="3" y="4" width="18" height="12" rx="2"/><path d="M8 20h8M12 16v4"/></svg>
            </span>
            <span className={styles.menuRowBody}><span className={styles.menuRowLabel}>{tr("Активные сеансы")}</span><span className={styles.menuRowSub}>{tr("Устройства и безопасность входа")}</span></span>
            <span className={styles.menuRowChevron} aria-hidden="true"><ChevronRight /></span>
          </button>
        </section>
        <DeferredPanel><BlockedUsersPanel /></DeferredPanel>
      </div>
    </ProfileFrame>;
  }

  return null;
}
