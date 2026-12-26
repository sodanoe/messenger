import { useState } from 'react';
import { tr } from '../i18n';
import { api } from '../services/api';
import useAppStore from '../store/useAppStore';
import toast from 'react-hot-toast';
import styles from './FileAttachment.module.css';
import InlineVideo from './InlineVideo';
import { inlineVideoType } from '../utils/inlineVideo';

function sizeLabel(size) {
  if (size >= 1024 ** 2) return (size / 1024 ** 2).toFixed(1) + ' MB';
  if (size >= 1024) return (size / 1024).toFixed(1) + ' KB';
  return size + ' B';
}

export default function FileAttachment({ attachment, inlineVideo = false, posterOwner = false }) {
  const [busy, setBusy] = useState(false);
  async function download() {
    if (busy) return;
    const sessionVersion = useAppStore.getState().sessionVersion;
    if (!/^\/media\/\d{4}\/\d{2}\/\d{2}\/[a-f0-9]{32}\.bin$/.test(attachment.url)) {
      toast.error(tr('Не удалось скачать файл')); return;
    }
    setBusy(true);
    try {
      const blob = await api(attachment.url, 'GET');
      if (useAppStore.getState().sessionVersion !== sessionVersion) return;
      const url = URL.createObjectURL(blob);
      const link = document.createElement('a');
      link.href = url; link.download = attachment.name;
      document.body.appendChild(link);
      link.click(); link.remove();
      setTimeout(() => URL.revokeObjectURL(url), 1000);
    } catch (e) { toast.error(e.message || tr('Не удалось скачать файл')); }
    finally { setBusy(false); }
  }
  const downloadButton = <button type="button" className={styles.file} disabled={busy} onClick={download} aria-label={tr('Скачать {}', attachment.name)}>
    <span aria-hidden="true">📎</span>
    <span className={styles.meta}><strong>{attachment.name}</strong><small>{busy ? tr('Скачивание…') : sizeLabel(attachment.size)}</small></span>
    <span aria-hidden="true">↓</span>
  </button>;
  return inlineVideo && inlineVideoType(attachment)
    ? <InlineVideo key={attachment.url} attachment={attachment} posterOwner={posterOwner} download={download} busy={busy} sizeLabel={sizeLabel(attachment.size)} />
    : downloadButton;
}
