# Local-only QA laboratory

These checks intentionally do not run in the VPS webhook's default `pytest tests/`.
The runner creates a new temporary source snapshot (without the installation's
environment file), PostgreSQL 19.0, Redis 8.12.2, two Uvicorn processes, random credentials
and media storage. Every published port is loopback-only. A nonce and non-default
ports guard optional tests. Only the containers and processes created by the run
are removed. Never point this suite at a real installation.

## Setup

Python 3.15 (3.12+ for compatible local tools), Node 26 LTS, local Docker and (for ops) Docker Compose:

```bash
python3 -m venv .venv-local-qa
.venv-local-qa/bin/python -m pip install -r tests/local/requirements.txt
.venv-local-qa/bin/python -m tests.local.install_tools k6 toxiproxy-server trivy gitleaks
.venv-local-qa/bin/python -m playwright install chromium firefox webkit
npm install --prefix "$HOME/.cache/messenger-local-qa/npm" --save-exact axe-core@4.14.1
```

The optional Linux/amd64 binaries are pinned and checksum-verified; they are
stored under `~/.cache/messenger-local-qa/bin`, never installed globally.
Browser OS dependencies depend on the host distribution. If Playwright reports
missing libraries, install the documented distro packages or use an isolated
library cache. The runner recognizes a private WebKit library cache in
`~/.cache/messenger-local-qa/webkit-libs/root/usr/lib/x86_64-linux-gnu`.
On other platforms install verified official tool packages separately.
A local Chrome executable is used when available.

## Profiles

```bash
.venv-local-qa/bin/python -m tests.local.runner smoke
.venv-local-qa/bin/python -m tests.local.runner fast
.venv-local-qa/bin/python -m tests.local.runner schema --seed 1147
.venv-local-qa/bin/python -m tests.local.runner extended --seed 8091
.venv-local-qa/bin/python -m tests.local.runner coverage
.venv-local-qa/bin/python -m tests.local.runner browser
.venv-local-qa/bin/python -m tests.local.runner browser-matrix
.venv-local-qa/bin/python -m tests.local.runner rich-browser
.venv-local-qa/bin/python -m tests.local.runner rich-browser-matrix
.venv-local-qa/bin/python -m tests.local.runner faults
.venv-local-qa/bin/python -m tests.local.runner postgres-baseline --seed 48
.venv-local-qa/bin/python -m tests.local.runner realtime-baseline --seed 50
.venv-local-qa/bin/python -m tests.local.runner load --load-max 3 --load-smoke
.venv-local-qa/bin/python -m tests.local.runner load --load-max 100
.venv-local-qa/bin/python -m tests.local.runner upgrade --from-ref <previous-local-commit>
.venv-local-qa/bin/python -m tests.local.runner security --scan-images
.venv-local-qa/bin/python -m tests.local.runner ops
```

- `fast` is the standard Python/Node/lint/build gate on GitHub Actions (public
  hosted runners, read-only checkout, no deployment credentials).
- `schema`: bounded ordinary-user Schemathesis checks of safe GET operations,
  including response/status/negative input checks. Never test production.
- `extended`: schema + explicit OpenAPI policy inventory + ACL matrices +
  Hypothesis state transitions; fault scenarios require the separate profile.
  A new API route must receive an explicit policy entry; this is classification
  coverage, not a claim that every possible operation is tested.
- `coverage`: branch measurement across pytest and both API processes,
  combined report/XML, not a vanity percentage.
- `browser`: full Python gate with disposable rich writes ON, then restart its
  two API workers OFF for existing Markdown `--suite all` browser regression.
- `browser-matrix`: actual Chromium/Firefox/WebKit desktop + Chromium Pixel and
  WebKit iPhone emulation, localized profile and chat navigation/keyboard checks and
  redacted/local axe rule reports, rich writes OFF. It does not replace a real phone.
- `rich-browser`: disposable rich writes ON, real browser `--suite rich`; and
  `rich-browser-matrix`: ON, `QA_RICH_MATRIX=1` with pinned axe-core/engine libraries.
  Runner verifies actual `/capabilities` of both workers before browser work.
  Python `fast`/`extended` exercise rich ON; installed-system default remains OFF.
  Run these profiles sequentially; see [rich-v1 gates](../../docs/en/TESTING.md#rich-v1-separate-onoff-gates-schema48).
  No physical-device or production claims.
- `faults`: Toxiproxy Redis/PostgreSQL outages, recovery, lost HTTP response
  and idempotent retry, restricted to runner-owned local proxies.
- `realtime-baseline`: opt-in two-worker recovery measurements with one real
  Chromium receiver, isolated Redis/WS proxy gaps, actual frame reorder, ACL
  and redacted metrics. Tiny smoke: `PYTHON=.venv-local-qa/bin/python bash tests/local/realtime_baseline_smoke.sh`.
  See the [runbook](../../docs/en/REALTIME_RECOVERY.md); no load profile concurrently.
- `postgres-baseline`: opt-in, local-only seeded PostgreSQL diagnostics with actual
  repository SELECTs, redacted EXPLAIN ANALYZE, serial HTTP timings, ACL and churn.
  Run the tiny smoke with `PYTHON=.venv-local-qa/bin/python bash tests/local/postgres_baseline_smoke.sh`.
  Larger fixtures and operating limits: [runbook](../../docs/en/POSTGRES_DIAGNOSTICS.md).
- `highload/messenger.js`: dedicated synthetic accounts/groups, staged traffic
  (up to 100 VUs), real HTTP and WebSocket delivery. Report p95/p99, own delivery,
  duplicates/errors and resource samples. Run alone for comparable baselines.
  Thresholds are provisional targets, not a production SLA.
- `upgrade`: previous exact ancestor commit with the same dependency lock,
  current source after a genuine Alembic upgrade of populated DB/media/Redis;
  verifies history, attachments, thread, read state and ACL. Different dependency
  locks require separate versioned images, not silently testing an old release
  with incompatible packages.
- `security`: pip-audit, npm audit, redacted Gitleaks history scan, Trivy source
  and optionally newly built disposable images, and Pyright baseline. Reports
  remain local. Findings are not auto-fixed; classify and review them. A secret
  scanner finding must not be copied into a public report.
- To run targeted mutation testing on the pure server-role predicates, install
  `tests/local/requirements-mutation.txt` into a separate venv at
  `~/.cache/messenger-local-qa/mutation-venv`, then use `runner mutation`.
  Mutmut operates only on a temporary snapshot, never on a developer checkout.

Default artifacts: `.qa-results/run-*`, excluded from git. A seed is recorded
for reproduction. The standard deployment suite does not install these optional
requirements or discover `tests/local/`. No automatic retries bypass business,
authorization, schema or performance failures.
