import { useState } from 'react';
import { tr,useLanguage } from '../../i18n';
import AdminInvitesPanel from './AdminInvitesPanel';
import AdminUsersPanel from './AdminUsersPanel';
import AdminBotsPanel from './AdminBotsPanel';
import AdminStoragePanel from './AdminStoragePanel';
import styles from './AdminInvitesPanel.module.css';

export default function AdminPanel() {
  useLanguage();
  const [tab,setTab] = useState('invites');
  return <div className={styles.workspaceLayout}>
    <div className={styles.tabs} role="group" aria-label={tr('Разделы админ-панели')}>
      <button type="button" aria-pressed={tab === 'invites'} onClick={()=>setTab('invites')}>{tr('Приглашения')}</button>
      <button type="button" aria-pressed={tab === 'users'} onClick={()=>setTab('users')}>{tr('Пользователи')}</button>
      <button type="button" aria-pressed={tab === 'bots'} onClick={()=>setTab('bots')}>{tr('Боты')}</button>
      <button type="button" aria-pressed={tab === 'storage'} onClick={()=>setTab('storage')}>{tr('Хранилище')}</button>
    </div>
    <div className={styles.workspaceContent}>
      {tab === 'invites' ? <AdminInvitesPanel /> : tab === 'users' ? <AdminUsersPanel /> : tab === 'bots' ? <AdminBotsPanel /> : <AdminStoragePanel />}
    </div>
  </div>;
}
