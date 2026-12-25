export const API_PREFIX = '/api/v1';

// VITE_API_URL can be the server origin (recommended) or already include v1.
export function resolveApiBase(origin, configuredUrl) {
  const base = (configuredUrl || origin).replace(/\/+$/, '');
  return base.endsWith(API_PREFIX) ? base : base + API_PREFIX;
}

export const API_BASE = () =>
  resolveApiBase(window.location.origin, import.meta.env.VITE_API_URL);
