# Changelog

## Unreleased

### Phase 0

- Added local-only Phase 0 reproducer and measured table for thread, `create_task`, `BackgroundTasks`, and daemon-thread patterns.
- Re-checked PyPI/GitHub names and Powertools docs; no blocking existing package found.
- No AWS calls, no publishing, no secrets.

### Phase 1

- Added core package: internal extension thread, per-request queue, `defer()`, `@after_response`, contextvars capture, deadline margin, drop/error hooks.
- Added fake Lambda Runtime + Extensions API server and tests; 91% coverage, ruff and mypy strict clean.

### Phase 1.5

- Confirmed `requires-python = ">=3.10"`; CI matrix covers Python 3.10–3.13 and all tests were re-run on 3.12.16.
- Added tests for raising handlers, 50 ms post-drain release, immediate release of empty/unwrapped invocations, back-to-back isolation, INVOKE request ID/deadline assertions, init registration failure, and loop-bound coroutines.
- Renamed the local Phase 0 column exactly and recorded FastAPI 0.165.0, Starlette 1.10.0, and Mangum 0.22.0 in `docs/evidence/phase0-local.json`.

### Pre-Phase-2

- Installed Python 3.12 with uv; added CI matrix for Python 3.10–3.13.
- Added tests for raising handlers, 50 ms release, empty/unwrapped release, back-to-back isolation, INVOKE-event keying/deadline, and loop-bound coroutine failure.

### Phase 2

- Added FastAPI/Mangum adapter (`Afterwork`, `wrap`) and stdlib-only AST checker CLI with AW001–AW004, JSON output, suppressions, flake8 entry point, and pre-commit hook.
- Added docs scaffold and rule pages; 38 tests now pass with 93% coverage.

### Phase 3 prep (Checkpoint A)

- Added generic SAM templates under `examples/` and write-only release material under `launch/`.
- Added `bench/README.md`; no benchmark result numbers are stored because no real AWS run occurred.
- Kept the repository private; no publish, deploy, visibility change, or spend.
