import process from "node:process";
import { execFileSync } from "node:child_process";
import { existsSync, readFileSync } from "node:fs";
import { createHash } from "node:crypto";
import { fileURLToPath } from "node:url";
import { defineConfig } from "vite";
import react from "@vitejs/plugin-react";
import { buildThirdPartyNotices } from "./scripts/third_party_notices.mjs";

// Build-time identity: pass the checkout commit into Docker explicitly. A
// local Git checkout can provide it itself; never invent a version in Docker.
function resolveBuildCommit() {
  const supplied = process.env.VITE_BUILD_SHA;
  if (supplied) return /^[0-9a-f]{7,40}$/i.test(supplied) ? supplied.slice(0, 12) : 'unknown';
  try {
    const cwd = fileURLToPath(new URL('.', import.meta.url));
    const git = (...args) => execFileSync('git', args, { cwd, encoding: 'utf8', stdio: ['ignore', 'pipe', 'ignore'] }).trim();
    const commit = git('rev-parse', '--short=12', 'HEAD');
    return git('status', '--porcelain') ? `${commit}-dirty` : commit;
  } catch {
    return 'unknown';
  }
}

const buildCommit = resolveBuildCommit();
const { version } = JSON.parse(readFileSync(new URL("./src/release.json", import.meta.url), "utf8"));
const releaseNotes = JSON.parse(readFileSync(new URL("./src/changelog.generated.json", import.meta.url), "utf8"));
const changelog = new URL("../CHANGELOG.md", import.meta.url);
const publicChangelog = new URL("./public/CHANGELOG.txt", import.meta.url);
const hash = source => createHash("sha256").update(source).digest("hex");
const validSummary = summary => summary && Object.keys(summary).length === 2 &&
  Array.isArray(summary.ru) && Array.isArray(summary.en) &&
  summary.ru.length >= 1 && summary.ru.length <= 3 && summary.ru.length === summary.en.length &&
  [summary.ru, summary.en].every(items => items.every(item => typeof item === 'string' && item.trim() && Array.from(item).length <= 300));
if (releaseNotes.releases[0]?.version !== version || !validSummary(releaseNotes.releases[0]?.summary) ||
  releaseNotes.releases.some(release => Object.hasOwn(release, 'summary') && !validSummary(release.summary)) ||
  !existsSync(publicChangelog) || hash(readFileSync(publicChangelog)) !== releaseNotes.source_sha256 ||
  (existsSync(changelog) && hash(readFileSync(changelog, "utf8").replace(/\r\n/g, "\n")) !== releaseNotes.source_sha256)
) {
  throw new Error("Release notes or raw changelog are stale: run python3 frontend/scripts/sync_changelog.py from the repository root");
}

const brand = JSON.parse(readFileSync(new URL("./src/branding.json", import.meta.url), "utf8"));
const manifest = JSON.parse(readFileSync(new URL("./public/manifest.json", import.meta.url), "utf8"));
if (manifest.name !== brand.name || manifest.short_name !== brand.short_name
    || manifest.description !== brand.description || manifest.start_url !== '/'
    || manifest.id !== undefined || manifest.scope !== undefined
    || manifest.icons?.[0]?.src !== brand.icon_192
    || manifest.icons?.[1]?.src !== brand.icon_512 || manifest.icons?.[2]?.src !== brand.icon_512) {
  throw new Error("Brand metadata is stale: run python3 frontend/scripts/sync_branding.py from the repository root");
}

const escapeHtml = value => String(value).replace(/[&<>"']/g, ch =>
  ({'&':'&amp;','<':'&lt;','>':'&gt;','"':'&quot;',"'":'&#39;'})[ch]);
const brandHtml = {
  __BRAND_NAME__: brand.name,
  __BRAND_SHORT_NAME__: brand.short_name,
  __BRAND_FAVICON__: brand.favicon,
  __BRAND_FAVICON_TYPE__: brand.favicon.endsWith('.svg') ? 'image/svg+xml' : 'image/png',
  __BRAND_APPLE_ICON__: brand.apple_touch_icon,
};
const brandPlugin = {
  name: 'public-brand-metadata',
  // Vite uses this for both the development server and static production HTML.
  transformIndexHtml(html) {
    return html.replace(/__BRAND_[A-Z_]+__/g, key => {
      if (!(key in brandHtml)) throw new Error("Unknown brand placeholder: " + key);
      return escapeHtml(brandHtml[key]);
    });
  },
};

function publicTextAssets(bundledModules = []) {
  const license = readFileSync(new URL('./LICENSE', import.meta.url), 'utf8');
  const canonical = new URL('../LICENSE', import.meta.url);
  if (existsSync(canonical) && readFileSync(canonical, 'utf8').replace(/\r\n/g, '\n') !== license.replace(/\r\n/g, '\n')) {
    throw new Error('Frontend project license differs from the canonical LICENSE');
  }
  return new Map([
    ['LICENSE.txt', license],
    ['THIRD_PARTY_NOTICES.txt', buildThirdPartyNotices(fileURLToPath(new URL('.', import.meta.url)), bundledModules) + '\n\n' + readFileSync(new URL('./licenses/giphy-attribution.txt', import.meta.url), 'utf8')],
    // A cached older JS bundle must not link to a newer release's raw notes.
    [`assets/changelog-${releaseNotes.source_sha256}.txt`, readFileSync(publicChangelog)],
  ]);
}

const licensePlugin = {
  name: 'messenger-public-text-assets',
  generateBundle(_options, bundle) {
    const bundledModules = Object.values(bundle).flatMap(item =>
      item.type === 'chunk' ? Object.keys(item.modules) : []);
    for (const [fileName, source] of publicTextAssets(bundledModules)) this.emitFile({ type:'asset', fileName, source });
  },
  configureServer(server) {
    // Serve the same notices in local Vite development instead of returning
    // the SPA fallback. Only fixed paths are exposed; no request-driven files.
    const assets = publicTextAssets();
    server.middlewares.use((request, response, next) => {
      const name = request.url?.split('?')[0].slice(1);
      const source = assets.get(name);
      if (source === undefined || !['GET', 'HEAD'].includes(request.method)) return next();
      response.setHeader('Content-Type', 'text/plain; charset=utf-8');
      response.setHeader('X-Content-Type-Options', 'nosniff');
      response.setHeader('Cache-Control', 'no-cache');
      response.end(request.method === 'HEAD' ? undefined : source);
    });
  },
};

export default defineConfig({
  define: { 'import.meta.env.VITE_BUILD_SHA': JSON.stringify(buildCommit) },
  plugins: [react(), brandPlugin, licensePlugin, {
    name: 'messenger-build-version',
    apply: 'build',
    generateBundle() {
      this.emitFile({
        type: 'asset', fileName: 'version.json',
        source: JSON.stringify({ version, commit: buildCommit }) + '\n',
      });
    },
  }],
  base: "/",
  server: {
    proxy: {
      "^/(api/v1|auth|users|contacts|chats|channels|mentions|search|media|admin|emojis|ws)(/|[?]|$)": {
        target: process.env.VITE_PROXY_TARGET || "http://127.0.0.1:8000",
        ws: true,
      },
    },
  },
});
