import { useEffect, useState } from 'react';
import useAppStore from '../store/useAppStore';
import { listMentions } from '../services/mentions';
import { listFollowedThreads } from '../services/threads';
import { summarizeMentions, summarizeThreads } from '../utils/sidebarBadges';

// One bounded page per revision, debounced and session-scoped. No polling and
// no extra persistent backend data. Old requests may not cross accounts.
function useSummary(account, session, revision, fetchPage, summarize) {
  const key = account == null ? null : `${account}:${session}`;
  const [snapshot,setSnapshot] = useState(null);
  useEffect(() => {
    if (key == null) return;
    const controller = new AbortController();
    const timer = setTimeout(async () => {
      try {
        const page = await fetchPage(null,controller.signal);
        if (!controller.signal.aborted && useAppStore.getState().sessionVersion === session) setSnapshot({key, value:summarize(page)});
      } catch {
        if (!controller.signal.aborted && useAppStore.getState().sessionVersion === session) setSnapshot({key,value:null});
      }
    }, 350);
    return () => {clearTimeout(timer);controller.abort();};
  },[key,session,revision,fetchPage,summarize]);
  return snapshot?.key === key ? snapshot?.value : null;
}
export function useSidebarBadges(account) {
  const session=useAppStore(s=>s.sessionVersion);
  const mentionsRevision=useAppStore(s=>s.mentionRevision);
  const threadsRevision=useAppStore(s=>s.threadInboxRevision);
  const mentions=useSummary(account,session,mentionsRevision,listMentions,summarizeMentions);
  const threads=useSummary(account,session,threadsRevision,listFollowedThreads,summarizeThreads);
  return {mentions,threads};
}
