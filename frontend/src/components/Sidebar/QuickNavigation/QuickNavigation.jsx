import { tr } from '../../../i18n';
import { badgeText } from '../../../utils/sidebarBadges';
import styles from './QuickNavigation.module.css';

export default function QuickNavigation({screen,onSelect,badges}) {
  const entries = [
    {key:'threads',label:'Мои треды',short:'Треды',icon:'☰',summary:badges.threads},
    {key:'mentions',label:'Упоминания',short:'Упоминания',icon:'@',summary:badges.mentions},
    {key:'saved',label:'Сохранённые',short:'',icon:'☆'},
  ];
  return <nav className={styles.bar} aria-label={tr('Разделы')} data-quick-navigation="">
    {entries.map(item => {
      const count = item.summary ? badgeText(item.summary.count,item.summary.partial) : '';
      return <button key={item.key} type="button" className={`${styles.button} ${item.key==='saved'?styles.saved:''}`}
        data-quick-nav={item.key} aria-label={tr(item.label)} title={tr(item.key==='saved'?'Сохранённые':item.label)}
        aria-current={screen===item.key?'page':undefined}
        aria-description={count ? tr('Новые события: {}',count) : undefined}
        onClick={()=>onSelect(screen===item.key?'chats':item.key)}>
        <span aria-hidden="true" className={styles.icon}>{item.icon}</span>
        {item.short && <span className={styles.label}>{tr(item.short)}</span>}
        {count && <span aria-hidden="true" className={styles.badge} data-nav-count={count}>{count}</span>}
      </button>;
    })}
  </nav>;
}
