import styles from './BuildVersion.module.css';

const commit = import.meta.env.VITE_BUILD_SHA || 'unknown';

export default function BuildVersion() {
  return <small className={styles.version} data-build-version={commit}>build {commit}</small>;
}
