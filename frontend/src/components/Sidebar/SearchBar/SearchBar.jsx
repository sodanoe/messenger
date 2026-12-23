import { tr } from '../../../i18n';
import { useState, useRef } from 'react';
import { searchUsers, ensureContact } from '../../../services/contacts';
import { api } from '../../../services/api';
import useAppStore from '../../../store/useAppStore';
import { initials } from '../../../utils/format';
import toast from 'react-hot-toast';
import styles from './SearchBar.module.css';

export default function SearchBar() {
  const [query, setQuery] = useState('');
  const [results, setResults] = useState(null);
  const timer = useRef(null);

  const chats = useAppStore(s => s.chats);
  const { setCurrentChat, setChats } = useAppStore.getState();

  const existingDMUserIds = new Set(
    (chats || []).filter(c => c.type === 'direct').map(c => c.other_user_id)
  );

  function onInput(val) {
    setQuery(val);
    const trimmed = val.trim();
    clearTimeout(timer.current);
    if (!trimmed) { setResults(null); return; }
    timer.current = setTimeout(() => doSearch(trimmed), 280);
  }

  async function doSearch(q) {
    try {
      const users = await searchUsers(q);
      setResults(users || []);
    } catch {
      setResults([]);
    }
  }

  function clearSearch() {
    setQuery('');
    setResults(null);
    clearTimeout(timer.current);
  }

  async function openDM(user) {
    clearSearch();
    try {
      await ensureContact(user.username);
      const chat = await api('/chats/direct', 'POST', { user_id: user.id });
      setCurrentChat({ type: 'direct', id: chat.id, name: user.username, is_online: user.is_online, other_user_id: user.id, avatar_url: user.avatar_url });
      const data = await api('/chats/', 'GET');
      if (data?.chats) setChats(data.chats);
    } catch (e) {
      toast.error(e.message);
    }
  }

  async function addAndChat(user) {
    try {
      await ensureContact(user.username);
    } catch (e) {
      toast.error(e.message);
      return;
    }
    try {
      const chat = await api('/chats/direct', 'POST', { user_id: user.id });
      toast.success(tr("{} добавлен", user.username));
      const data = await api('/chats/', 'GET');
      if (data?.chats) setChats(data.chats);
      clearSearch();
      setCurrentChat({ type: 'direct', id: chat.id, name: user.username, is_online: user.is_online, other_user_id: user.id, avatar_url: user.avatar_url });
    } catch (e) {
      toast.error(e.message);
    }
  }

  return (
    <div className={styles.wrap}>
      <div className={styles.inputRow}>
        <input
          className={styles.input}
          value={query}
          onChange={(e) => onInput(e.target.value)}
          placeholder={tr("Поиск…")}
          autoComplete="off"
        />
        {query && (
          <button className={styles.clear} onClick={clearSearch}>✕</button>
        )}
      </div>

      {results !== null && (
        <div className={styles.results}>
          {results.length === 0 ? (
            <div className={styles.empty}>{tr("Никого не найдено")}</div>
          ) : (
            results.map((u) => {
              const isContact = existingDMUserIds.has(u.id);
              return (
                <div key={u.id} className={styles.item}>
                  <div className={styles.avatar}>
                    {initials(u.username || '?')}
                    {u.is_online && <div className={styles.onlineDot} />}
                  </div>
                  <div className={styles.info}>
                    <div className={styles.name}>{u.username || tr("Без имени")}</div>
                    <div className={styles.status} style={{ color: u.is_online ? 'var(--green)' : undefined }}>
                      {u.is_online ? '● online' : 'offline'}
                    </div>
                  </div>
                  <div className={styles.actions}>
                    {isContact ? (
                      <>
                        <span className={styles.alreadyBtn}>{tr("✓ добавлен")}</span>
                        <button className={styles.actionBtn} onClick={() => openDM(u)}>💬</button>
                      </>
                    ) : (
                      <>
                        <button className={`${styles.actionBtn} ${styles.add}`} onClick={() => addAndChat(u)}>＋</button>
                        <button className={styles.actionBtn} onClick={() => openDM(u)}>💬</button>
                      </>
                    )}
                  </div>
                </div>
              );
            })
          )}
        </div>
      )}
    </div>
  );
}