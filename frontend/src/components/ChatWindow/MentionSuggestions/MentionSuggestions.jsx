import { tr } from '../../../i18n';
import styles from './MentionSuggestions.module.css';

export default function MentionSuggestions({ composer }) {
  if (!composer.items.length) return null;
  return <div id={composer.listId} className={styles.list} role="listbox" aria-label={tr('Упомянуть участника')}>
    {composer.items.map((item, index) => <button key={item.group ?? item.user_id} id={`${composer.listId}-${index}`} type="button" role="option"
      aria-selected={index === composer.activeIndex} className={index === composer.activeIndex ? styles.selected : ''}
      onMouseDown={event => event.preventDefault()} onClick={() => composer.select(item)}>
      <span>{item.group === 'channel' ? tr('Все участники чата') : item.group === 'here' ? tr('Участники онлайн') : item.username}</span><small>{item.token}</small>
    </button>)}
  </div>;
}
