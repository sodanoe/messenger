import process from "node:process";
import { execFileSync } from "node:child_process";
import { existsSync, readFileSync } from "node:fs";
import { createHash } from "node:crypto";
import { fileURLToPath } from "node:url";
import { defineConfig } from "vite";
import react from "@vitejs/plugin-react";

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
if (releaseNotes.releases[0]?.version !== version || (
  existsSync(changelog) && createHash("sha256").update(readFileSync(changelog, "utf8").replace(/\r\n/g, "\n")).digest("hex") !== releaseNotes.source_sha256
)) {
  throw new Error("Release notes are stale: run python3 frontend/scripts/sync_changelog.py from the repository root");
}

export default defineConfig({
  define: { 'import.meta.env.VITE_BUILD_SHA': JSON.stringify(buildCommit) },
  plugins: [react(), {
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
