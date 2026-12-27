import { totpError } from '../../services/totp';
import useTotpStepUp from '../../hooks/useTotpStepUp';
import { StepUpField } from '../TotpFields';
import { tr, useLanguage, setLanguage } from '../../i18n';
import { ACCENTS } from '../../utils/appearance';
import TemporaryDndSettings from './TemporaryDndSettings';
import ScheduledDndSettings from './ScheduledDndSettings';
import { lazy, Suspense, useRef, useState } from 'react';
import { notificationLevel } from '../../utils/notificationPreferences';
import { setAccountNotifications } from '../../services/notificationPreferences';
import { useNotificationPermission } from '../../hooks/useNotifications';
import { api, IMAGE_ACCEPT, logoutSession, uploadAvatar } from '../../services/api';
import useAppStore from '../../store/useAppStore';
import BuildVersion from '../BuildVersion';
import RecoveryNotice from './RecoveryNotice';
import DeferredBoundary from '../DeferredBoundary';
import { requestApplicationReload } from '../../services/appReload';
import { Avatar } from '../PrivateImage';
import { initials } from '../../utils/format';
import { getAvatarColor } from '../../utils/avatarColor';
import { ChevronLeft, ChevronRight } from './SidebarIcons';
import toast from 'react-hot-toast';
import styles from './Sidebar.module.css';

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
    <Suspense fallback={<p role="status" className={styles.deferredPanel}>{tr("Загрузка…")}</p>}>
      {children}
    </Suspense>
  </DeferredBoundary>;
}

// The visible section title is the start of the accessible name, so it
// remains usable with voice control. Include the action for screen readers.
function ProfileSubHeader({ title, onBack }) {
  return <button type="button" className={styles.subHeader} onClick={onBack} aria-label={`${title} — ${tr("Назад к профилю")}`}>
    <span className={styles.subHeaderBack} aria-hidden="true"><ChevronLeft /></span>
    <span className={styles.subHeaderTitle}>{title}</span>
  </button>;
}

export default function ProfilePanel({ screen, setScreen, theme, setTheme, accent, setAccent, header, onOpenAdmin }) {
  const language = useLanguage();
  const me = useAppStore(s => s.me);
  const isAdmin = useAppStore(s => s.isAdmin);
  const { setMe } = useAppStore.getState();
  const fileInputRef = useRef(null);

  const notifications = notificationLevel(me);
  const {permission,requestPermission} = useNotificationPermission();
  const [notificationBusy, setNotificationBusy] = useState(false);
  const [presenceBusy, setPresenceBusy] = useState(false);
  const [editName, setEditName] = useState('');
  const [editStatus, setEditStatus] = useState('');
  const [oldPass, setOldPass] = useState('');
  const [newPass, setNewPass] = useState('');
  const [confirmPass, setConfirmPass] = useState('');
  const factor=useTotpStepUp(screen==='privacy');
  const [passwordBusy,setPasswordBusy]=useState(false);
  const [showOld, setShowOld] = useState(false);
  const [showNew, setShowNew] = useState(false);
  const [showConfirm, setShowConfirm] = useState(false);

  function openEditProfile() {
    setEditName(me?.username || '');
    setEditStatus(me?.status || '');
    setScreen('editProfile');
  }

  async function handleAvatarChange(e) {
    const file = e.target.files?.[0];
    if (!file) return;
    e.target.value = '';
    try {
      const data = await uploadAvatar(file);
      setMe({ ...useAppStore.getState().me, avatar_url: data.url, avatar_id: data.id });
      toast.success(tr("Аватар обновлён"));
    } catch (err) {
      toast.error(err.message);
    }
  }

  async function deleteAvatar() {
    if (!me?.avatar_id || !confirm(tr("Удалить текущее фото профиля?"))) return;
    try {
      await api('/users/me/avatar/' + me.avatar_id, 'DELETE');
      setMe(await api('/users/me'));
    } catch (error) {
      toast.error(error.message);
    }
  }

  async function saveProfile() {
    try {
      setMe(await api('/users/me', 'PATCH', { username: editName.trim(), status: editStatus }));
      toast.success(tr("Сохранено"));
      setScreen('profile');
    } catch (e) {
      toast.error(e.message);
    }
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

  async function savePassword() {
    if(passwordBusy||!factor.ready)return;
    if (!oldPass || newPass.length < 6 || new TextEncoder().encode(newPass).length > 72) {
      toast.error(tr("Укажите старый пароль и новый от 6 символов до 72 байт"));
      return;
    }
    if (newPass !== confirmPass) {
      toast.error(tr("Пароли не совпадают"));
      return;
    }
    setPasswordBusy(true);
    try {
      await api('/auth/change-password', 'POST', {
        old_password: oldPass,
        new_password: newPass,...factor.body(),
      },false);
      toast.success(tr("Пароль изменён. Войдите заново"));
      useAppStore.getState().logout();
    } catch (e) {
      toast.error(factor.status===true&&[401,403,429].includes(e.status)?tr(totpError(e)):e.message);
    } finally {setPasswordBusy(false);setOldPass('');factor.clear();}
  }

  function renderProfileSummary(editable = false) {
    return <div className={styles.profileCard}>
      <div className={styles.profileAvatar} style={!me?.avatar_url ? {background:getAvatarColor(me?.username)} : {}}>
        <Avatar path={me?.avatar_url}>{initials(me?.username || '?')}</Avatar>
      </div>
      {editable && <>
        <input ref={fileInputRef} type="file" accept={IMAGE_ACCEPT} hidden onChange={handleAvatarChange}/>
        <button type="button" className={styles.photoAction} onClick={()=>fileInputRef.current?.click()}>{tr(me?.avatar_url ? "Сменить фото" : "Добавить фото")}</button>
        {me?.avatar_id && <button type="button" className={styles.photoAction} onClick={deleteAvatar}>{tr("Удалить фото")}</button>}
      </>}
      <div className={styles.profileName}>{me?.username}</div>
      <div className={styles.profileUsername}>@{me?.username}</div>
      {me?.status && <div className={styles.profileUsername}>{me.status}</div>}
      <div className={styles.profileOnlineBadge}>{tr("В сети")}</div>
    </div>;
  }

  if (screen === 'profile') {
    return (
      <aside className={`${styles.sidebar} sidebar`}>
        {header}
        <div className={styles.panel}>
          {renderProfileSummary(true)}
          <BuildVersion />
          <RecoveryNotice />
          <div className={styles.profileMenu}>
            <div className={styles.profileSection}>
              <button type="button" className={styles.menuRow} onClick={openEditProfile}>
                <span className={styles.menuRowIcon}>
                  <svg width="18" height="18" viewBox="0 0 24 24" fill="none" stroke="currentColor" strokeWidth="2" strokeLinecap="round" strokeLinejoin="round">
                    <path d="M20 21v-2a4 4 0 0 0-4-4H8a4 4 0 0 0-4 4v2" /><circle cx="12" cy="7" r="4" />
                  </svg>
                </span>
                <div className={styles.menuRowBody}>
                  <div className={styles.menuRowLabel}>{tr("Редактировать профиль")}</div>
                  <div className={styles.menuRowSub}>{tr("Имя, статус")}</div>
                </div>
                <span className={styles.menuRowChevron}><ChevronRight /></span>
              </button>
              <button type="button" className={styles.menuRow} onClick={() => setScreen('settings')}>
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
              <button type="button" className={styles.menuRow} onClick={() => setScreen('privacy')}>
                <span className={styles.menuRowIcon}>
                  <svg width="18" height="18" viewBox="0 0 24 24" fill="none" stroke="currentColor" strokeWidth="2" strokeLinecap="round" strokeLinejoin="round">
                    <path d="M12 22s8-4 8-10V5l-8-3-8 3v7c0 6 8 10 8 10z" />
                  </svg>
                </span>
                <div className={styles.menuRowBody}>
                  <div className={styles.menuRowLabel}>{tr("Конфиденциальность")}</div>
                  <div className={styles.menuRowSub}>{tr("Пароль и блокировки")}</div>
                </div>
                <span className={styles.menuRowChevron}><ChevronRight /></span>
              </button>
              <button type="button" className={styles.menuRow} onClick={() => setScreen('about')}>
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
            <div className={styles.profileSection}>
              <button type="button" className={styles.menuRow} onClick={() => setScreen('sessions')}>
                <span className={styles.menuRowIcon}>
                  <svg width="18" height="18" viewBox="0 0 24 24" fill="none" stroke="currentColor" strokeWidth="1.7" strokeLinecap="round"><rect x="3" y="4" width="18" height="12" rx="2"/><path d="M8 20h8M12 16v4"/></svg>
                </span>
                <div className={styles.menuRowBody}><div className={styles.menuRowLabel}>{tr("Активные сеансы")}</div><div className={styles.menuRowSub}>{tr("Устройства и безопасность входа")}</div></div>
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
        </div>
      </aside>
    );
  }

  if (screen === 'sessions') {
    return <aside className={styles.sidebar + ' sidebar'}>
      {header}
      <div className={styles.panel}>
        <ProfileSubHeader title={tr("Активные сеансы")} onBack={() => setScreen('profile')} />
        <DeferredPanel><SessionsPanel /></DeferredPanel>
      </div>
    </aside>;
  }

  if (screen === 'about') {
    return <aside className={styles.sidebar + ' sidebar'}>
      {header}
      <div className={styles.panel}>
        <ProfileSubHeader title={tr("О приложении")} onBack={() => setScreen('profile')} />
        <DeferredPanel><AboutPanel /></DeferredPanel>
      </div>
    </aside>;
  }

  if (screen === 'editProfile') {
    return (
      <aside className={`${styles.sidebar} sidebar`}>
        {header}
        <div className={styles.panel}>
          {renderProfileSummary(false)}
          <div className={styles.subScreen}>
            <ProfileSubHeader title={tr("Редактировать профиль")} onBack={() => setScreen('profile')} />
            <div className={styles.subContent}>
              <div className={styles.fieldGroup}>
                <label className={styles.fieldLabel}>{tr("Имя")}</label>
                <input className={styles.fieldInput} maxLength={64} disabled={isAdmin} value={editName} onChange={(e) => setEditName(e.target.value)} placeholder={tr("Введи имя")} />
                <span className={styles.fieldHint}>{tr("Видно собеседникам")}</span>
              </div>
              <div className={styles.fieldGroup}>
                <label className={styles.fieldLabel}>{tr("Статус")}</label>
                <input className={styles.fieldInput} maxLength={160} value={editStatus} onChange={(e) => setEditStatus(e.target.value)} placeholder={tr("Что делаешь?")} />
                <span className={styles.fieldHint}>{tr("Видно собеседникам")}</span>
              </div>
              <button className={styles.saveBtn} onClick={saveProfile}>{tr("Сохранить")}</button>
            </div>
          </div>
        </div>
      </aside>
    );
  }

  if (screen === 'settings') {
    const themes = [
      { id: 'system', label: tr("Системная") },
      { id: 'dark', label: tr("Тёмная") },
      { id: 'light', label: tr("Светлая") },
    ];
    return (
      <aside className={`${styles.sidebar} sidebar`}>
        {header}
        <div className={styles.panel}>
          {renderProfileSummary(false)}
          <div className={styles.subScreen}>
            <ProfileSubHeader title={tr("Настройки")} onBack={() => setScreen('profile')} />
            <div className={styles.subContent}>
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
                    aria-pressed={accent===id} title={tr(palette.label)} onClick={()=>setAccent(id)}>
                    <span className={styles.accentSwatch} style={{'--swatch-light':palette.light,'--swatch-dark':palette.dark}} aria-hidden="true">{accent===id?'✓':''}</span>
                    <span>{tr(palette.label)}</span>
                  </button>)}
                </div>
                <span className={styles.fieldHint}>{tr('Акцент применяется сразу и не зависит от темы.')}</span>
              </div>
              <div className={styles.fieldGroup}>
                <div className={styles.fieldLabel}>{tr("Уведомления")}</div>
                <div className={styles.settingRow}>
                  <span className={styles.settingIcon}>
                    <svg width="18" height="18" viewBox="0 0 24 24" fill="none" stroke="currentColor" strokeWidth="2" strokeLinecap="round" strokeLinejoin="round">
                      <path d="M18 8A6 6 0 0 0 6 8c0 7-3 9-3 9h18s-3-2-3-9" /><path d="M13.73 21a2 2 0 0 1-3.46 0" />
                    </svg>
                  </span>
                  <select className={styles.language} aria-label={tr("Режим уведомлений")} value={notifications}
                    disabled={!me?.id || notificationBusy} onChange={event => changeNotificationLevel(event.target.value)}>
                    <option value="all">{tr("Все сообщения")}</option>
                    <option value="mentions">{tr("Личные сообщения и упоминания")}</option>
                    <option value="off">{tr("Отключены")}</option>
                  </select>
                </div>
                <div className={styles.fieldHint}>{tr("На всех устройствах. Беззвучные чаты исключены из уведомлений, счётчики непрочитанных сохраняются.")}</div>
                <TemporaryDndSettings />
                <ScheduledDndSettings />
                <div className={styles.settingRow}>
                  <span className={styles.settingLabel}>{tr("Браузерные уведомления")}</span>
                  {permission === 'default' ? <button className={styles.permissionBtn} type="button" onClick={requestPermission}>{tr("Разрешить")}</button>
                    : <span className={styles.permissionState}>{tr(permission === 'granted' ? "Разрешены" : permission === 'denied' ? "Запрещены браузером" : "Недоступны")}</span>}
                </div>
                <div className={styles.fieldHint}>{tr(permission === 'denied' ? "Разрешение можно изменить в настройках сайта в браузере." : "Разрешение действует только в этом браузере. Уведомления приходят, пока приложение открыто.")}</div>
              </div>
              <div className={styles.fieldGroup}>
                <div className={styles.fieldLabel}>{tr("Язык")}</div>
                <div className={styles.menuRow} style={{ padding: '8px 0', borderRadius: 8 }}>
                  <span className={styles.settingIcon}>
                    <svg width="18" height="18" viewBox="0 0 24 24" fill="none" stroke="currentColor" strokeWidth="2" strokeLinecap="round" strokeLinejoin="round">
                      <circle cx="12" cy="12" r="10" /><line x1="2" y1="12" x2="22" y2="12" />
                      <path d="M12 2a15.3 15.3 0 0 1 4 10 15.3 15.3 0 0 1-4 10 15.3 15.3 0 0 1-4-10 15.3 15.3 0 0 1 4-10z" />
                    </svg>
                  </span>
                  <select className={styles.language} aria-label={tr("Язык")} value={language}
                    onChange={event => setLanguage(event.target.value)}>
                    <option value="ru" lang="ru">Русский</option>
                    <option value="en" lang="en">English</option>
                  </select>
                </div>
              </div>
            </div>
          </div>
        </div>
      </aside>
    );
  }

  if (screen === 'privacy') {
    return (
      <aside className={`${styles.sidebar} sidebar`}>
        {header}
        <div className={styles.panel}>
          {renderProfileSummary(false)}
          <div className={styles.subScreen}>
            <ProfileSubHeader title={tr("Конфиденциальность")} onBack={() => setScreen('profile')} />
            <div className={styles.subContent}>
              <button type="button" className={styles.privacyToggle} role="switch" aria-checked={me?.show_last_seen !== false}
                disabled={!me || presenceBusy} aria-label={tr("Показывать время последней активности")} onClick={toggleLastSeen}>
                <span><strong>{tr("Показывать время последней активности")}</strong>
                  <small>{tr("Контакты видят, когда вы были в сети. Онлайн-статус остаётся видимым.")}</small></span>
                <span className={`${styles.toggle} ${me?.show_last_seen !== false ? styles.on : styles.off}`} aria-hidden="true">
                  <span className={styles.toggleKnob} />
                </span>
              </button>
              <div className={styles.fieldGroup}>
                <label className={styles.fieldLabel}>{tr("Введите старый пароль")}</label>
                <div className={styles.passwordWrap}>
                  <input className={styles.fieldInput} type={showOld ? 'text' : 'password'} value={oldPass} onChange={(e) => setOldPass(e.target.value)} placeholder="••••••" />
                  <button type="button" className={styles.eyeBtn} aria-label={tr(showOld ? "Скрыть пароль" : "Показать пароль")} aria-pressed={showOld} onClick={() => setShowOld((v) => !v)}>{showOld ? '🙈' : '👁'}</button>
                </div>
              </div>
              <div className={styles.fieldGroup}>
                <label className={styles.fieldLabel}>{tr("Введите новый пароль")}</label>
                <div className={styles.passwordWrap}>
                  <input className={styles.fieldInput} type={showNew ? 'text' : 'password'} value={newPass} onChange={(e) => setNewPass(e.target.value)} placeholder="••••••" />
                  <button type="button" className={styles.eyeBtn} aria-label={tr(showNew ? "Скрыть пароль" : "Показать пароль")} aria-pressed={showNew} onClick={() => setShowNew((v) => !v)}>{showNew ? '🙈' : '👁'}</button>
                </div>
              </div>
              <div className={styles.fieldGroup}>
                <label className={styles.fieldLabel}>{tr("Повторите новый пароль")}</label>
                <div className={styles.passwordWrap}>
                  <input className={styles.fieldInput} type={showConfirm ? 'text' : 'password'} value={confirmPass} onChange={(e) => setConfirmPass(e.target.value)} placeholder="••••••" />
                  <button type="button" className={styles.eyeBtn} aria-label={tr(showConfirm ? "Скрыть пароль" : "Показать пароль")} aria-pressed={showConfirm} onClick={() => setShowConfirm((v) => !v)}>{showConfirm ? '🙈' : '👁'}</button>
                </div>
              </div>
              <p className={styles.fieldHint}>{tr("После смены пароля нужно войти заново на всех устройствах.")}</p>
              <StepUpField factor={factor} busy={passwordBusy}/>
              <button className={styles.saveBtn} disabled={passwordBusy||!factor.ready} onClick={savePassword}>{tr("Сохранить")}</button>
              <DeferredPanel><TotpPanel /></DeferredPanel>
              {!me?.can_manage_roles && <DeferredPanel><PersonalRecoveryPanel key={me?.id} /></DeferredPanel>}
              <DeferredPanel><BlockedUsersPanel /></DeferredPanel>
            </div>
          </div>
        </div>
      </aside>
    );
  }

  return null;
}
