#!/usr/bin/env bash
# Run on the host after migrations. No redirects or SPA fallback accepted.
set -eu
base=${1:-http://127.0.0.1:8000}
for ((attempt=1; attempt<=${READY_ATTEMPTS:-15}; attempt++)); do
    if result=$(curl --noproxy '*' -fsS --max-time 5 -w '%{http_code}' "${base%/}/health/ready") &&
       [[ "$result" == '{"status":"ready"}200' ]]; then
        exit 0
    fi
    sleep 1
done
echo "Messenger readiness failed" >&2
exit 1
