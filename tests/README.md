# Test suites

- `unit/`: offline server modules and HTTP/WS contracts, no running API required.
- `integration/`: live API and Redis, grouped into identity, conversations, messages, media_files, realtime, runtime and security.
- `client/`: isolated Node.js tests, grouped by function.
- `browser/`: Playwright suites and shared browser setup.
- `ops/`: disposable-stack installation, backup/restore and on-disk smoke checks.
- `support/`: shared Python helpers; test modules never import other test modules.

See [Testing](../docs/TESTING.md) for running the entire suite or selected sets.
