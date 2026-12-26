import { useState } from 'react';
import { tr } from '../../i18n';
import { api } from '../../services/api';
import useAppStore from '../../store/useAppStore';
import { fmtDateTime } from '../../utils/format';
import toast from 'react-hot-toast';
import styles from './Sidebar.module.css';

export default function RecoveryNotice() {
  const me = useAppStore(s=>s.me);
  const [busy,setBusy] = useState(false);
  if (!me?.recovery_requested_at && !me?.recovery_used_at && !me?.recovery_pending) return null;

  async function cancel() {
    if (busy) return;
    const session = useAppStore.getState().sessionVersion;
    setBusy(true);
    try {
      await api('/auth/password-reset','DELETE');
      const profile = await api('/users/me');
      if (useAppStore.getState().sessionVersion === session) useAppStore.getState().setMe(profile);
      toast.success(tr("Код восстановления отменён"));
    } catch (error) { toast.error(error.message); }
    finally { setBusy(false); }
  }

  return <section className={styles.recoveryNotice} aria-label={tr("Безопасность аккаунта")}>
    <strong>{tr("Безопасность аккаунта")}</strong>
    {me.recovery_requested_at && <small>{tr("Код восстановления выдан: {}",fmtDateTime(me.recovery_requested_at))}</small>}
    {me.recovery_used_at && <small>{tr("Восстановление пароля: {}",fmtDateTime(me.recovery_used_at))}</small>}
    {me.recovery_pending && <>
      <small>{tr("Если вы не запрашивали восстановление, отмените выданный код.")}</small>
      <button type="button" className={styles.permissionBtn} disabled={busy} onClick={cancel}>{tr("Отменить код восстановления")}</button>
    </>}
  </section>;
}
