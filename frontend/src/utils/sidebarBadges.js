// Existing inbox endpoints are cursor-paginated. Never present a known page
// as an exact global count; the plus sign expresses the lower bound.
export function summarizeMentions(page) {
  const byChat = {};
  let count = 0;
  for (const item of page.mentions || []) {
    if (item.read !== false) continue;
    count += 1;
    byChat[item.chat_id] = (byChat[item.chat_id] || 0) + 1;
  }
  return {count, partial:page.next_cursor != null, byChat};
}
export function summarizeThreads(page) {
  const count = (page.threads || []).reduce((sum,item) => sum + Math.max(0,Number(item.unread_count)||0),0);
  return {count, partial:page.next_cursor != null};
}
export function badgeText(count, partial = false) {
  if (count > 999) return '999+';
  if (count > 0) return `${count}${partial ? '+' : ''}`;
  return partial ? '…' : '';
}
