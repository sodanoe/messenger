import { useState } from 'react';
import { tr,useLanguage } from '../../i18n';
import useAppStore from '../../store/useAppStore';
import AdminAuditPanel from './AdminAuditPanel';
import AdminInvitesPanel from './AdminInvitesPanel';
import AdminUsersPanel from './AdminUsersPanel';
import AdminBotsPanel from './AdminBotsPanel';
import AdminStoragePanel from './AdminStoragePanel';
import AdminGiphyPanel from './AdminGiphyPanel';
import styles from './AdminInvitesPanel.module.css';

export default function AdminPanel() {
  useLanguage();
  const canAudit = useAppStore(s=>Boolean(s.me?.can_manage_roles));
  const [tab,setTab] = useState('invites');
  const active = ['audit','giphy'].includes(tab) && !canAudit ? 'invites' : tab;
  return <div className={styles.workspaceLayout}>
    <div className={styles.tabs} role="group" aria-label={tr('Разделы админ-панели')}>
      <button type="button" aria-pressed={active === 'invites'} onClick={()=>setTab('invites')}>{tr('Приглашения')}</button>
      <button type="button" aria-pressed={active === 'users'} onClick={()=>setTab('users')}>{tr('Пользователи')}</button>
      <button type="button" aria-pressed={active === 'bots'} onClick={()=>setTab('bots')}>{tr('Боты')}</button>
      <button type="button" aria-pressed={active === 'storage'} onClick={()=>setTab('storage')}>{tr('Хранилище')}</button>
      {canAudit && <button type="button" aria-pressed={active === 'giphy'} onClick={()=>setTab('giphy')}>GIPHY</button>}
      {canAudit && <button type="button" aria-pressed={active === 'audit'} onClick={()=>setTab('audit')}>{tr('Журнал')}</button>}
    </div>
    <div className={styles.workspaceContent}>
      {active === 'invites' && <AdminInvitesPanel />}
      {active === 'users' && <AdminUsersPanel />}
      {active === 'bots' && <AdminBotsPanel />}
      {active === 'storage' && <AdminStoragePanel />}
      {active === 'audit' && <AdminAuditPanel />}
      {active === 'giphy' && <AdminGiphyPanel />}
    </div>
  </div>;
}
