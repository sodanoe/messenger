import { useState } from 'react';
import brand from '../../branding.json';
import { tr, useLanguage } from '../../i18n';
import notes from '../../changelog.generated.json';
import BuildVersion from '../BuildVersion';
import styles from './AboutPanel.module.css';

const sectionTitles = {
  Added: 'Добавлено', Changed: 'Изменено', Fixed: 'Исправлено',
  Notes: 'Заметки к выпуску', Security: 'Безопасность', Removed: 'Удалено', Deprecated: 'Устаревшее',
};

function InlineNote({ text }) {
  // React escapes content. Relative documentation links are not SPA routes.
  return text.split(/(`[^`]+`|\[[^\]]+\]\([^)]*\))/g).map((part, index) => {
    if (part.startsWith('`') && part.endsWith('`')) return <code key={index}>{part.slice(1, -1)}</code>;
    const link = /^\[([^\]]+)\]\(([^)]+)\)$/.exec(part);
    return <span key={index}>{link ? link[1] + ' (' + link[2] + ')' : part}</span>;
  });
}

export default function AboutPanel() {
  const language = useLanguage();
  const [count, setCount] = useState(5);
  return <section className={styles.about} aria-label={tr("О приложении")}>
    <div className={styles.appInfo}>
      <img src={brand.favicon} alt="" width="50" height="50" />
      <h2>{brand.name}</h2>
      <BuildVersion />
      <p className={styles.license}>© 2026 Sergey Nogin (sodanoe) {tr("и соавторы")} · <a href="/LICENSE.txt" target="_blank" rel="noopener noreferrer">MIT</a></p>
      <a className={styles.license} href="/THIRD_PARTY_NOTICES.txt" target="_blank" rel="noopener noreferrer">{tr("Лицензии сторонних компонентов")}</a>
    </div>
    <section className={styles.history} aria-label={tr("История версий")}>
      <h3>{tr("История версий")}</h3>
      {language !== 'ru' && <p className={styles.note}>{tr("Журнал релизов ведётся на русском")}</p>}
      {notes.releases.slice(0, count).map((release, index) => (
        <details key={release.version} className={styles.release} open={index === 0}>
          <summary>
            <strong>v{release.version}</strong>
            <time dateTime={release.date}>{release.date}</time>
          </summary>
          <div className={styles.sections}>
            {release.sections.map((section, i) => <div key={i}>
              <h4>{tr(sectionTitles[section.heading] || section.heading)}</h4>
              <ul>{section.items.map((item, j) => <li key={j}><InlineNote text={item} /></li>)}</ul>
            </div>)}
          </div>
        </details>
      ))}
      {count < notes.releases.length && <button className={styles.more} type="button" onClick={() => setCount(n => n + 5)}>{tr("Ещё версии")}</button>}
    </section>
  </section>;
}
