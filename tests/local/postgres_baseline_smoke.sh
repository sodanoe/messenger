#!/usr/bin/env bash
# Small local-only baseline proof; never target an existing installation.
set -euo pipefail
cd "$(dirname "$0")/../.."
exec "${PYTHON:-python3}" -m tests.local.runner postgres-baseline \
  --seed 48 --pg-messages 1000 --pg-chats 20 --pg-samples 3 --pg-distribution balanced
