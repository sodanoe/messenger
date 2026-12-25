import { tr } from '../../../i18n';
import styles from './MentionSuggestions.module.css';

export default function MentionSuggestions({ composer }) {
  if (!composer.items.length) return null;
  return <div className={styles.list} role="listbox" aria-label={tr('Упомянуть участника')}>
    {composer.items.map((item, index) => <button key={item.user_id} type="button" role="option"
      aria-selected={index === composer.activeIndex} className={index === composer.activeIndex ? styles.selected : ''}
      onMouseDown={event => event.preventDefault()} onClick={() => composer.select(item)}>
      <span>{item.username}</span><small>{item.token}</small>
    </button>)}
  </div>;
}
