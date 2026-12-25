const VERSION = /^\d+\.\d+\.\d+(?:-[0-9a-z.-]+)?$/i;
const COMMIT = /^[0-9a-f]{7,40}(?:-dirty)?$/i;

export function parseBuildVersion(value) {
  if (!value || typeof value.version !== 'string' || value.version.length > 64 || !VERSION.test(value.version)) return null;
  if (typeof value.commit !== 'string' || !COMMIT.test(value.commit) && value.commit !== 'unknown') return null;
  return {version:value.version, commit:value.commit.toLowerCase()};
}

export function changedBuild(current, candidate) {
  const local = parseBuildVersion(current);
  const remote = parseBuildVersion(candidate);
  if (!local || !remote) return false;
  return local.version !== remote.version || (
    local.commit !== 'unknown' && remote.commit !== 'unknown' && local.commit !== remote.commit
  );
}

export async function checkBuild(current, {signal, fetcher = fetch, now = Date.now} = {}) {
  const response = await fetcher('/version.json?check=' + now(), {
    cache: 'no-store', credentials: 'same-origin', headers: {Accept:'application/json'}, signal,
  });
  if (!response.ok) return undefined;
  const remote = parseBuildVersion(await response.json());
  if (!remote) return undefined;
  return changedBuild(current, remote) ? remote : null;
}

export function freshPageUrl(href, target, now = Date.now) {
  const url = new URL(href);
  url.searchParams.set('_app_update', target.version + '-' + target.commit + '-' + now());
  return url.href;
}

export function hasActiveComposerWork(state) {
  return Boolean(state.composerOperations || state.isUploading || Object.values(state.directDraftSends || {}).some(Boolean));
}

export function hasUnsavedComposerWork(state, textSaved = false) {
  const input = state.inputRef?.current;
  const currentId = String(state.currentChat?.id);
  const storedDraft = Object.entries(state.drafts || {}).some(([id, value]) => (id !== currentId || !input) && Boolean(value));
  return Boolean(!textSaved && (input?.value || storedDraft) || state.pendingMedia || state.replyTo ||
    Object.values(state.failedSends || {}).some(items => items?.length) ||
    Object.values(state.threadDrafts || {}).some(draft => !textSaved && draft?.content || draft?.media || draft?.retry));
}
