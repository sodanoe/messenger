import { useEffect, useState } from 'react';
import { tr } from '../i18n';
import { pickerTheme } from '../utils/emojiPicker';
import styles from './EmojiPicker.module.css';

// Keep imports separate so the picker code and its data load in parallel.
// Neither is needed to read a conversation or type a message.
export default function EmojiPicker({ language, custom, onSelect, failedContent = null }) {
  const [resources, setResources] = useState(null);
  useEffect(() => {
    let active = true;
    Promise.all([
      import('@emoji-mart/react'),
      import('@emoji-mart/data'),
      language === 'ru' ? import('@emoji-mart/data/i18n/ru.json') : null,
    ]).then(([picker, data, locale]) => {
      if (active) setResources({ Picker: picker.default, data: data.default, i18n: locale?.default });
    }).catch(() => {
      if (active) {
        setResources({ failed: true });
        window.dispatchEvent(new Event('msng:lazy-load-error'));
      }
    });
    return () => { active = false; };
  }, [language]);

  if (!resources || resources.failed) {
    return (
      <div className={styles.placeholder}>
        <p role="status">{resources?.failed ? tr("Не удалось загрузить эмодзи") : tr("Загрузка…")}</p>
        {resources?.failed && failedContent}
      </div>
    );
  }
  const { Picker, data, i18n } = resources;
  return (
    <Picker
      data={data}
      custom={custom}
      onEmojiSelect={onSelect}
      theme={pickerTheme(localStorage.getItem("theme"))}
      locale={language}
      i18n={i18n}
      set="native"
      previewPosition="none"
      skinTonePosition="none"
      maxFrequentRows={1}
    />
  );
}

