import styles from './BuildVersion.module.css';
import release from '../release.json';

const commit = import.meta.env.VITE_BUILD_SHA || 'unknown';

export default function BuildVersion() {
  return <small className={styles.version} data-build-version={commit} data-release-version={release.version}>v{release.version} · build {commit}</small>;
}
