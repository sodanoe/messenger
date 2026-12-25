import styles from './BuildVersion.module.css';
import { currentBuild } from '../utils/currentBuild';

const {commit, version} = currentBuild;

export default function BuildVersion() {
  return <small className={styles.version} data-build-version={commit} data-release-version={version}>v{version} · build {commit}</small>;
}
