import { useState } from 'react';
import { tr } from '../../../i18n';
import { updateChannelPosting } from '../../../services/channels';
import toast from 'react-hot-toast';
import styles from './GroupInfoModal.module.css';

export default function ChannelPostingSettings({ chat, members, refresh }) {
  const [policy, setPolicy] = useState(chat.channel?.posting_policy || 'open');
  const [authors, setAuthors] = useState(() => new Set(members
    .filter(member => member.role !== 'admin' && member.channel_author && member.is_active !== false)
    .map(member => member.id)));
  const [busy, setBusy] = useState(false);
  const candidates = members.filter(member => member.role !== 'admin' && member.is_active !== false);
  function toggle(id) {
    setAuthors(previous => {
      const updated = new Set(previous);
      if (updated.has(id)) updated.delete(id); else updated.add(id);
      return updated;
    });
  }
  async function save(event) {
    event.preventDefault();
    if (busy) return;
    setBusy(true);
    try {
      await updateChannelPosting(chat.id, policy, [...authors]);
      await refresh();
    } catch (error) {
      toast.error(error.message);
    } finally { setBusy(false); }
  }
  return <form className={styles.metadataForm} onSubmit={save} aria-label={tr('Права на публикации')}>
    <label>{tr('Публикации')}
      <select value={policy} disabled={busy} onChange={event => setPolicy(event.target.value)}>
        <option value="open">{tr('Все участники')}</option>
        <option value="news">{tr('Только владелец и авторы')}</option>
      </select>
    </label>
    {policy === 'news' && <>
      <p className={styles.adminHint}>{tr('Все участники могут отвечать в ветках и ставить реакции.')}</p>
      <strong>{tr('Авторы')}</strong>
      {candidates.map(member => <label key={member.id}>
        <input type="checkbox" checked={authors.has(member.id)} disabled={busy} onChange={() => toggle(member.id)} />
        {member.username}
      </label>)}
    </>}
    <div className={styles.metadataActions}>
      <button type="submit" className={styles.metadataSave} disabled={busy || !members.length}>
        {tr('Сохранить')}
      </button>
    </div>
  </form>;
}
