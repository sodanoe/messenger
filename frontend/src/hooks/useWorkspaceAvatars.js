import { useEffect, useState } from 'react';
import { useInterfaceStyle } from '../store/interfaceStyle';
import { getGroupMembers } from '../services/groups';
import useAppStore from '../store/useAppStore';

const EMPTY = new Map();

// Only the work-style group view needs member photos; one bounded roster
// request instead of a request per message. Departed users use initials.
export function useWorkspaceAvatars(chat) {
  const workspace = useInterfaceStyle(s => s.mode === 'workspace');
  const revision = useAppStore(s => s.membershipRevision);
  const id = workspace && chat?.type === 'group' ? chat.id : null;
  const [roster, setRoster] = useState(null);
  useEffect(() => {
    if (!id) return;
    const controller = new AbortController();
    getGroupMembers(id, controller.signal).then(result => {
      if (!controller.signal.aborted) {
        setRoster({ id, avatars: new Map(result.members.map(member => [member.id, member.avatar_url])) });
      }
    }).catch(() => { /* names and initials remain usable */ });
    return () => controller.abort();
  }, [id, revision]);
  return id && roster?.id === id ? roster.avatars : EMPTY;
}
