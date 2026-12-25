// Remove only the obsolete classic/workspace choice on upgrade.
export function clearRetiredLayoutPreference(storage = localStorage) {
  try { storage.removeItem('messenger:interface-style'); } catch { /* private browsing */ }
}
