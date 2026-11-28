# Changelog

## Unreleased

### Phase 0

- Added local-only Phase 0 reproducer and measured table for thread, `create_task`, `BackgroundTasks`, and daemon-thread patterns.
- Re-checked PyPI/GitHub names and Powertools docs; no blocking existing package found.
- No AWS calls, no publishing, no secrets.

### Phase 1

- Added core package: internal extension thread, per-request queue, `defer()`, `@after_response`, contextvars capture, deadline margin, drop/error hooks.
- Added fake Lambda Runtime + Extensions API server and tests; 91% coverage, ruff and mypy strict clean.

### Pre-Phase-2

- Installed Python 3.12 with uv; added CI matrix for Python 3.10–3.13.
- Added tests for raising handlers, 50 ms release, empty/unwrapped release, back-to-back isolation, INVOKE-event keying/deadline, and loop-bound coroutine failure.

### Phase 2

- Added FastAPI/Mangum adapter (`Afterwork`, `wrap`) and stdlib-only AST checker CLI with AW001–AW004, JSON output, suppressions, flake8 entry point, and pre-commit hook.
- Added docs scaffold and rule pages; coverage now 92% across 31 tests.
