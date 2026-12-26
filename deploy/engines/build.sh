#!/usr/bin/env bash
# Build patched local images from immutable official bases; no containers/data touched.
set -euo pipefail
cd "$(dirname "${BASH_SOURCE[0]}")"
case "${1:-}" in ""|--if-missing) ;; *) echo "Usage: $0 [--if-missing]" >&2; exit 64;; esac
for engine in postgres redis; do
    case "$engine" in
      postgres) tag=messenger-postgres:19.0-r1; file=Postgres.Dockerfile ;;
      redis) tag=messenger-redis:8.12.2-r1; file=Redis.Dockerfile ;;
    esac
    if [[ "${1:-}" == --if-missing ]] && docker image inspect "$tag" >/dev/null 2>&1; then
        continue
    fi
    docker build --no-cache -f "$file" -t "$tag" .
done
