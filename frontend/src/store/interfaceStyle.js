import { create } from 'zustand';

export const INTERFACE_STYLE_KEY = 'messenger:interface-style';
export const normalizeInterfaceStyle = value => value === 'workspace' ? 'workspace' : 'classic';

function initialStyle() {
  try {
    return normalizeInterfaceStyle(localStorage.getItem(INTERFACE_STYLE_KEY));
  } catch {
    return 'classic';
  }
}

// A device preference, independent of color theme, auth and message state.
export const useInterfaceStyle = create(set => ({
  mode: initialStyle(),
  setMode: (value, persist = true) => {
    const mode = normalizeInterfaceStyle(value);
    if (persist) {
      try { localStorage.setItem(INTERFACE_STYLE_KEY, mode); } catch { /* private browsing */ }
    }
    set({ mode });
  },
}));
