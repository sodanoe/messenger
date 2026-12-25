import release from '../release.json';

export const currentBuild = Object.freeze({
  version: release.version,
  commit: import.meta.env.VITE_BUILD_SHA || 'unknown',
});
