import { tr } from '../../../../i18n';
import { lazy, Suspense, useState } from 'react';
import DeferredBoundary from '../../../DeferredBoundary';
import { highlightMatches } from '../../../../utils/messageContent';
import styles from './CodeBlock.module.css';

const HighlightedCode = lazy(() => import('./HighlightedCode'));

const SUPPORTED = new Set([
  'javascript', 'js', 'jsx', 'typescript', 'ts', 'tsx',
  'python', 'py', 'bash', 'sh', 'shell',
  'json', 'yaml', 'yml', 'docker', 'dockerfile',
  'sql', 'css', 'markup', 'html', 'xml',
  'markdown', 'md', 'kotlin', 'diff',
]);

function CopyIcon() {
  return (
    <svg width="14" height="14" viewBox="0 0 24 24" fill="none" stroke="currentColor" strokeWidth="2" strokeLinecap="round" strokeLinejoin="round">
      <rect x="9" y="9" width="13" height="13" rx="2" ry="2" />
      <path d="M5 15H4a2 2 0 0 1-2-2V4a2 2 0 0 1 2-2h9a2 2 0 0 1 2 2v1" />
    </svg>
  );
}

export default function CodeBlock({ lang, code, query, selected }) {
  const [copied, setCopied] = useState(false);
  const normalizedLang = (lang || '').toLowerCase();
  const isSupported = SUPPORTED.has(normalizedLang);

  async function handleCopy() {
    try {
      await navigator.clipboard.writeText(code);
      setCopied(true);
      setTimeout(() => setCopied(false), 1500);
    } catch {
      // intentional
    }
  }

  return (
    <div className={styles.wrap} onClick={(e) => e.stopPropagation()}>
      <div className={styles.header}>
        <span className={styles.lang}>{normalizedLang || tr("код")}</span>
        <button className={styles.copyBtn} onClick={handleCopy}>
          {copied ? (
            <>{tr("✓ Скопировано")}</>
          ) : (
            <>
              <CopyIcon />
              {tr("Копировать")}
            </>
          )}
        </button>
      </div>

      {isSupported && !(query && code.toLowerCase().includes(query)) ? (
        <DeferredBoundary fallback={<pre className={styles.wrapPlain}><code>{code}</code></pre>}>
          <Suspense fallback={<pre className={styles.wrapPlain}><code>{code}</code></pre>}>
            <HighlightedCode lang={normalizedLang} code={code} />
          </Suspense>
        </DeferredBoundary>
      ) : (
        <pre className={styles.plain}><code>{highlightMatches(code, query, selected)}</code></pre>
      )}
    </div>
  );
}
