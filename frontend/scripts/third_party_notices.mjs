import { existsSync, lstatSync, readFileSync, readdirSync, realpathSync } from 'node:fs';
import { isAbsolute, resolve, relative, sep } from 'node:path';

const MAX_NOTICE_BYTES = 256 * 1024;
const noticeName = /^(licen[cs]e|copying|notice)([._-]|$)/i;
const extra = new Map([
  ['format@0.2.2', 'format-0.2.2.txt'],
  ['highlightjs-vue@1.0.0', 'highlightjs-vue-1.0.0.txt'],
]);
// These dev-marked packages supply generated browser runtime helpers as well
// as build tools (Vite's modulepreload polyfill and Rolldown's module wrapper).
const runtimeHelpers = new Set(['node_modules/vite', 'node_modules/rolldown']);

function within(root, target) {
  const part = relative(root, target);
  return Boolean(part) && !isAbsolute(part) && part !== '..' && !part.startsWith('..' + sep);
}

function text(path, boundary, limit = MAX_NOTICE_BYTES) {
  const info = lstatSync(path);
  const canonical = realpathSync(path);
  if (!info.isFile() || canonical !== path || !within(boundary, canonical) || info.size > limit) {
    throw new Error('Invalid license/notice file');
  }
  const value = readFileSync(path, 'utf8').replace(/\r\n/g, '\n').trim();
  if (!value) throw new Error('Empty license/notice file');
  return value;
}

/** Derive notices from package-lock, actual installed production packages and bundled build helpers. */
export function buildThirdPartyNotices(frontendRoot, bundledModules = []) {
  const root = realpathSync(frontendRoot);
  const modules = resolve(root, 'node_modules');
  const lock = JSON.parse(text(resolve(root, 'package-lock.json'), root, 4 * 1024 * 1024));
  const bundled = bundledModules.filter(id => isAbsolute(id)).map(id => resolve(id));
  const entries = Object.entries(lock.packages);
  // A bundled module may belong to a nested node_modules directory. Select
  // its nearest package root so dev-only ancestors are not misattributed.
  const locations = entries.map(([location]) => location).filter(Boolean).map(location => resolve(root, location))
    .sort((a,b) => b.length - a.length);
  const bundledPackages = new Set(bundled.map(id => locations.find(directory => within(directory, id))).filter(Boolean));
  const lines = [
    'Third-party notices for Messenger frontend',
    'The application license does not replace the licenses of these components.',
    'Generated from installed production dependencies, build runtime helpers, and package-lock.json.',
    '',
  ];
  for (const [location, entry] of entries.sort(([a],[b]) => a.localeCompare(b, 'en'))) {
    if (!location) continue;
    const directory = resolve(root, location);
    if (!within(modules, directory)) throw new Error('Invalid package-lock path');
    if (entry.dev && !runtimeHelpers.has(location) && !bundledPackages.has(directory)) continue;
    if (!existsSync(directory) && entry.optional && !bundledPackages.has(directory)) continue;
    if (realpathSync(directory) !== directory) throw new Error('Unexpected dependency path');
    const data = JSON.parse(text(resolve(directory, 'package.json'), directory));
    if (data.version !== entry.version) throw new Error('Dependency version differs from lock: ' + location);
    const id = data.name + '@' + data.version;
    const declared = data.license || data.licenses?.map(item => item.type).join(' OR ') || entry.license || 'See included notice';
    lines.push('='.repeat(64), id, 'Declared license: ' + declared);
    const files = readdirSync(directory, {withFileTypes:true}).filter(item => noticeName.test(item.name))
      .map(item => item.name).sort();
    for (const filename of files) lines.push('--- ' + filename + ' ---', text(resolve(directory, filename), directory), '');
    if (!files.some(filename => /^(licen[cs]e|copying)([._-]|$)/i.test(filename))) {
      const fallback = extra.get(id);
      if (!fallback) throw new Error('No reviewed license/notice for runtime dependency: ' + id);
      lines.push(text(resolve(root, 'licenses', fallback), resolve(root, 'licenses')), '');
    }
  }
  return lines.join('\n') + '\n';
}
