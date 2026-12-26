#!/usr/bin/env bash
# Small local-only recovery proof; never target an existing installation.
set -euo pipefail
cd "$(dirname "$0")/../.."
exec "${PYTHON:-python3}" -m tests.local.runner realtime-baseline \
  --seed 50 --rt-rounds 1 --rt-healthy-samples 3
