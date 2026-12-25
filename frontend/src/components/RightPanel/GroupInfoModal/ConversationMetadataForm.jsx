import { useState } from 'react';
import { tr } from '../../../i18n';
import toast from 'react-hot-toast';
import styles from './GroupInfoModal.module.css';

export default function ConversationMetadataForm({ chat, onSave, onCancel }) {
  const [name, setName] = useState(chat.name || '');
  const [description, setDescription] = useState(chat.channel?.description || '');
  const [busy, setBusy] = useState(false);

  async function submit(event) {
    event.preventDefault();
    if (busy || !name.trim()) return;
    setBusy(true);
    try {
      await onSave(name.trim(), description.trim());
    } catch (error) {
      toast.error(error.message);
    } finally { setBusy(false); }
  }

  return <form className={styles.metadataForm} onSubmit={submit}
    aria-label={tr(chat.channel ? 'Редактировать канал' : 'Переименовать группу')}>
    <label>{tr(chat.channel ? 'Название канала' : 'Название группы')}
      <input autoFocus required maxLength={128} value={name} onChange={event => setName(event.target.value)} />
    </label>
    {chat.channel && <label>{tr('Описание (необязательно)')}
      <textarea maxLength={512} rows={3} value={description} onChange={event => setDescription(event.target.value)} />
    </label>}
    <div className={styles.metadataActions}>
      <button type="button" disabled={busy} onClick={onCancel}>{tr('Отмена')}</button>
      <button type="submit" className={styles.metadataSave} disabled={busy || !name.trim()}>{tr('Сохранить')}</button>
    </div>
  </form>;
}
